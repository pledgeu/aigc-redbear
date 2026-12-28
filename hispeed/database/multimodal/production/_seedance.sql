-- This compares the effective persisted task specification with returned metadata.
-- No prompt, URL, token, gateway job ID, safety ID, callback or draft ID is projected.
DO $$ BEGIN
 IF to_regclass('hs_mm_observe.seedance_specs') IS NOT NULL AND
    obj_description(to_regclass('hs_mm_observe.seedance_specs'),'pg_class')
     IS DISTINCT FROM 'hispeed/media-read/v1/seedance_specs'
 THEN RAISE EXCEPTION 'Unrecognized seedance_specs view'; END IF;
END $$;
CREATE OR REPLACE VIEW hs_mm_observe.seedance_specs WITH (security_barrier=true) AS
SELECT m.request_id,m.gt,k.param,
       val.requested,val.returned,
       CASE WHEN k.param IN ('callback_url','draft_task_id','safety_identifier') THEN 'private'
            WHEN raw.req IS NULL OR raw.req='null'::jsonb THEN 'not_set'
            WHEN val.requested IS NULL THEN 'invalid'
            WHEN raw.res IS NULL OR raw.res='null'::jsonb THEN 'not_returned'
            WHEN val.returned IS NULL THEN 'invalid'
            WHEN (k.param IN ('seed','duration') AND val.requested='-1')
              OR (k.param='ratio' AND val.requested='adaptive')
              OR (k.param='omni_reference_task_type' AND val.requested='auto') THEN 'automatic'
            WHEN raw.req=raw.res THEN 'match' ELSE 'mismatch' END AS comparison
FROM hs_mm_observe.media_requests m JOIN hidata_common.generate_tasks t ON t.id=m.task_pk
CROSS JOIN (VALUES
    ('resolution', '^(480p|720p|1080p|4k)$','string'),
    ('ratio', '^(adaptive|16:9|9:16|1:1|4:3|3:4|21:9)$','string'),
    ('duration','^(-1|[4-9]|[12][0-9]|30)$','number'),
    ('seed','^(-1|[0-9]{1,10})$','number'),
    ('generate_audio','^(true|false)$','boolean'),
    ('watermark','^(true|false)$','boolean'),
    ('return_last_frame','^(true|false)$','boolean'),
    ('draft','^(true|false)$','boolean'),
    ('output_format','^(mp4|mov)$','string'),
    ('omni_reference_task_type','^(auto|reference|edit|extend)$','string'),
    ('service_tier','^default$','string'),
    ('execution_expires_after','^[0-9]{4,6}$','number'),
    ('priority','^[0-9]$','number'),
    ('web_search','^(true|false)$','boolean'),
    ('callback_url',NULL,NULL),('draft_task_id',NULL,NULL),('safety_identifier',NULL,NULL)
) k(param,allowed,kind)
CROSS JOIN LATERAL (
    SELECT t.params->k.param AS req,t.result_summary->'provider_metadata'->k.param AS res
) raw
CROSS JOIN LATERAL (
    SELECT CASE WHEN jsonb_typeof(raw.req)=k.kind AND (raw.req#>>'{}')~k.allowed THEN raw.req#>>'{}' END AS requested,
           CASE WHEN jsonb_typeof(raw.res)=k.kind AND (raw.res#>>'{}')~k.allowed THEN raw.res#>>'{}'
                WHEN k.param='ratio' AND jsonb_typeof(raw.res)='string'
                    AND (raw.res#>>'{}')~'^[1-9][0-9]{0,3}:[1-9][0-9]{0,3}$'
                THEN CASE WHEN greatest(split_part(raw.res#>>'{}',':',1)::int,split_part(raw.res#>>'{}',':',2)::int)
                           <=least(8192,4*least(split_part(raw.res#>>'{}',':',1)::int,split_part(raw.res#>>'{}',':',2)::int))
                          THEN raw.res#>>'{}' END END AS returned
) val
WHERE m.public_model IN ('doubao-seedance-2-5-260628','dreamkey-seedance-2-5');
COMMENT ON VIEW hs_mm_observe.seedance_specs IS 'hispeed/media-read/v1/seedance_specs';
