-- Current immutable release snapshots only. Re-run after publishing a new version.
SET LOCAL search_path=hs_mm,hidata_common,pg_catalog,pg_temp;
CREATE TEMP TABLE active_native ON COMMIT DROP AS
 WITH releases AS (
 SELECT o.id AS pub,o.active_version AS version,o.public_id,m.model_type,
        coalesce((v.snapshot->>'retail_multiplier')::numeric,1.5) AS factor,
        coalesce(c.catalog#>'{file_inputs,roles}','[]'::jsonb) AS roles,
        c.catalog->>'category' AS category,
        coalesce((c.catalog#>>'{file_inputs,max_files}')::integer,0) AS max_files
 FROM open_model_publications o JOIN ai_models m ON m.id=o.model_id
 JOIN open_model_publication_versions v ON v.publication_id=o.id AND v.version=o.active_version
 LEFT JOIN open_media_connections c ON c.id=o.open_media_connection_id
 WHERE o.enabled AND m.status=1
 ), inputs AS (
 SELECT s.*, ARRAY(SELECT DISTINCT r->>'type' FROM jsonb_array_elements(s.roles) r
            WHERE r->>'type' IN ('image','video','audio') AND s.max_files>0
             AND (s.category IS DISTINCT FROM 'audio' OR r->>'type'='audio')
             AND coalesce(r->>'field','')<>'' AND (r->>'max_count')::integer>0 ORDER BY 1) AS media
 FROM releases s)
 SELECT * FROM inputs WHERE (model_type IN ('image','audio','video') AND (category IS NULL OR category=model_type))
   OR (model_type='text' AND category IN ('chat','audio') AND cardinality(media)>0);

-- A media-to-text version has a separate profile per required input modality.
CREATE TEMP TABLE native_profiles ON COMMIT DROP AS
 SELECT a.*,mt.required,CASE WHEN model_type='text' THEN 'understand_'||mt.required ELSE 'generate' END AS op
 FROM active_native a CROSS JOIN LATERAL unnest(CASE WHEN model_type='text' THEN media ELSE ARRAY[model_type::text] END) mt(required);
INSERT INTO capabilities(publication_id,version,family,operation,profile,execution)
 SELECT pub,version,CASE WHEN model_type='text' THEN 'multimodal' ELSE model_type END,op,'native_tx_v1','async'
 FROM native_profiles ON CONFLICT DO NOTHING;
CREATE TEMP TABLE native_map ON COMMIT DROP AS
 SELECT p.*,c.id AS cap FROM native_profiles p JOIN capabilities c ON c.publication_id=p.pub AND c.version=p.version
    AND c.operation=p.op AND c.profile='native_tx_v1' AND c.execution='async' AND NOT c.sealed;
INSERT INTO ports(capability_id,direction,role,modality,min_count,max_count)
 SELECT cap,'in','prompt','text',0,1 FROM native_map
 UNION ALL SELECT cap,'out','result',model_type,1,1000 FROM native_map
 UNION ALL SELECT cap,'in','source_'||kind,kind,(model_type='text' AND kind=required)::int,
   greatest(1,max_files,CASE WHEN public_id='dreamkey-seedance-2-5' THEN 12 ELSE 0 END)
 FROM native_map CROSS JOIN LATERAL unnest(CASE WHEN public_id='dreamkey-seedance-2-5'
 THEN ARRAY['image','audio','video'] ELSE media END) f(kind);
UPDATE capabilities SET enabled=true WHERE id IN(SELECT cap FROM native_map);
INSERT INTO tariffs(capability_id,side,currency,starts_at,multiplier,sealed)
 SELECT cap,'sale','CNY',transaction_timestamp(),factor,true FROM native_map;
DO $$
BEGIN
 IF EXISTS(SELECT FROM native_profiles p LEFT JOIN capabilities c ON c.publication_id=p.pub AND c.version=p.version
      AND c.operation=p.op AND c.profile='native_tx_v1' AND c.execution='async'
    LEFT JOIN tariffs f ON f.id=select_tariff(c.id,clock_timestamp(),NULL,NULL)
    WHERE NOT coalesce(c.enabled AND c.sealed AND f.multiplier=p.factor,false))
 THEN RAISE EXCEPTION 'Missing immutable media price binding'; END IF;
END $$;
SELECT model_type,count(*) FROM active_native GROUP BY 1 ORDER BY 1;
