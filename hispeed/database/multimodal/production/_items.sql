-- Prefer partitioned usage facts per direction and modality. If the native
-- writer has no facts, project its recorded file metadata without synthesising
-- prices or claiming that legacy duration is a measured codec duration.
CREATE VIEW hs_mm_observe.media_items WITH (security_barrier=true) AS
SELECT m.request_id,m.gt,'hs_mm'::text AS evidence,i.direction,i.modality,i.item_no::bigint,
       coalesce(im.width_px,v.width_px)::bigint AS width_px, coalesce(im.height_px,v.height_px)::bigint AS height_px,
       coalesce(v.duration_ms,a.duration_ms) AS duration_ms,v.generated_ms,v.frame_count,
       a.sample_rate_hz::bigint AS sample_rate_hz,a.audio_tokens,
       CASE WHEN coalesce(im.resolution,v.resolution) ~ '^[0-9]{2,5}([pP]|x[0-9]{2,5})$|^[1-9][kK]$'
            THEN coalesce(im.resolution,v.resolution) END AS resolution
FROM hs_mm_observe.media_requests m JOIN hs_mm.requests q ON q.id=m.request_id
JOIN hs_mm.io_items i ON i.request_id=q.id AND i.accepted_at=q.created_at
LEFT JOIN hs_mm.image_usage im ON im.request_id=i.request_id AND im.accepted_at=i.accepted_at AND im.item_no=i.item_no
LEFT JOIN hs_mm.video_usage v ON v.request_id=i.request_id AND v.accepted_at=i.accepted_at AND v.item_no=i.item_no
LEFT JOIN hs_mm.audio_usage a ON a.request_id=i.request_id AND a.accepted_at=i.accepted_at AND a.item_no=i.item_no
WHERE i.modality IN ('image','video','audio')
UNION ALL
SELECT m.request_id,m.gt,'native_metadata'::text,b.direction,b.modality,b.item_no,
       CASE WHEN val.w ~ '^[1-9][0-9]{0,7}$' THEN val.w::bigint END,
       CASE WHEN val.h ~ '^[1-9][0-9]{0,7}$' THEN val.h::bigint END,
       CASE WHEN val.ms ~ '^[0-9]{1,14}$' THEN val.ms::bigint
            WHEN val.seconds ~ '^[0-9]{1,10}([.][0-9]{1,12})?$' THEN round(val.seconds::numeric*1000)::bigint END,
       NULL::bigint,
       CASE WHEN val.frames ~ '^[0-9]{1,14}$' THEN val.frames::bigint END,
       CASE WHEN val.sample_rate ~ '^[1-9][0-9]{0,7}$' THEN val.sample_rate::bigint END,
       NULL::bigint,
       CASE WHEN val.res ~ '^[0-9]{2,5}([pP]|x[0-9]{2,5})$|^[1-9][kK]$' THEN val.res END
FROM hs_mm_observe.media_requests m
JOIN hidata_common.generate_tasks t ON t.id=m.task_pk
CROSS JOIN LATERAL (
   SELECT 'in'::text AS direction,coalesce(i.obj->>'file_type',f.file_type) AS modality,
          i.n AS item_no,i.obj AS meta
   FROM jsonb_array_elements(CASE WHEN jsonb_typeof(t.input_files)='array' THEN t.input_files ELSE '[]'::jsonb END)
        WITH ORDINALITY AS i(obj,n)
   LEFT JOIN hidata_common.files f ON f.user_id=t.user_id AND i.obj->>'file_type' IS NULL
      AND f.id=CASE WHEN i.obj->>'id' ~ '^[1-9][0-9]{0,17}$' THEN (i.obj->>'id')::bigint END
   UNION ALL
   SELECT 'out'::text,o.output_type,o.id,
          (CASE WHEN jsonb_typeof(f.metadata)='object' THEN f.metadata ELSE '{}'::jsonb END)
          || (CASE WHEN jsonb_typeof(o.metadata)='object' THEN o.metadata ELSE '{}'::jsonb END)
     FROM hidata_common.generate_task_outputs o LEFT JOIN hidata_common.files f
       ON f.id=o.file_id AND f.user_id=t.user_id AND f.file_type=o.output_type
    WHERE o.generation_task_pk=t.id AND o.user_id=t.user_id
) b
CROSS JOIN LATERAL (
   SELECT coalesce(b.meta->>'width',b.meta#>>'{media_info,width}') AS w,
          coalesce(b.meta->>'height',b.meta#>>'{media_info,height}') AS h,
          coalesce(b.meta->>'duration_ms',b.meta#>>'{media_info,duration_ms}') AS ms,
          coalesce(b.meta->>'duration',b.meta#>>'{media_info,duration}') AS seconds,
          coalesce(b.meta->>'frame_count',b.meta#>>'{media_info,frame_count}',b.meta#>>'{provider_metadata,frames}') AS frames,
          coalesce(b.meta->>'sample_rate',b.meta#>>'{media_info,sample_rate}') AS sample_rate,
          coalesce(b.meta->>'resolution',b.meta#>>'{provider_metadata,resolution}') AS res
) val
WHERE b.modality IN ('image','video','audio')
  AND NOT EXISTS (
     SELECT FROM hs_mm.requests q JOIN hs_mm.io_items i ON i.request_id=q.id AND i.accepted_at=q.created_at
      WHERE q.id=m.request_id AND i.direction=b.direction AND i.modality=b.modality
  );
COMMENT ON VIEW hs_mm_observe.media_items IS 'hispeed/media-read/v1/media_items';
