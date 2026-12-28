-- Accepted public generations and playground submissions. One row per existing GT.
-- Capture media inputs to text-result jobs (ASR, vision), never text-only chat.
CREATE VIEW hs_mm_observe.media_requests WITH (security_barrier=true) AS
SELECT g.id AS request_id, t.id AS task_pk, t.task_id AS gt, g.created_at AS accepted_at,
       g.public_model, t.model_id,
       CASE WHEN q.id IS NOT NULL AND q.application_id=g.application_id AND q.user_id=t.user_id
                  AND q.key_id IS NOT DISTINCT FROM g.key_id THEN
                   CASE WHEN c.profile='native_tx_v1' THEN 'native_tx_v1' ELSE 'hs_mm' END
            WHEN q.id IS NOT NULL OR g.snapshot ? 'hs_mm' OR t.pricing_snapshot ? 'hs_mm' THEN 'review'
            ELSE 'original' END AS writer,
       g.source, coalesce(c.family,
           CASE WHEN m.model_type IN ('image','audio','video','multimodal') THEN m.model_type
                WHEN t.task_type LIKE '%\_to\_image' THEN 'image'
                WHEN t.task_type LIKE '%\_to\_video' THEN 'video'
                WHEN t.task_type LIKE '%\_to\_audio' THEN 'audio'
                ELSE 'multimodal' END) AS family,
       t.task_type, q.capability_id, q.sale_tariff_id,
       coalesce(c.version,CASE WHEN g.snapshot->>'model_version' ~ '^[0-9]{1,9}$'
                             THEN (g.snapshot->>'model_version')::integer END) AS release_version,
       t.status, t.progress, t.submitted_at, t.started_at, t.finished_at,
       coalesce(ctrl.step='review',false) OR coalesce(t.error_code='PROVIDER_RECONCILIATION_REQUIRED',false)
           AS needs_review, ctrl.step AS mm_step, ctrl.retry_count AS mm_retries,
       t.dispatch_attempts, d.status AS webhook_status, d.attempts AS webhook_attempts,
       t.quoted_point AS quoted_points,t.cost_point AS charged_points
FROM hidata_common.open_generations g JOIN hidata_common.generate_tasks t ON t.id=g.task_id
LEFT JOIN hidata_common.ai_models m ON m.id=t.model_id
LEFT JOIN hs_mm.requests q ON q.generation_id=g.id
LEFT JOIN hs_mm.capabilities c ON c.id=q.capability_id
LEFT JOIN hs_mm.task_control ctrl ON ctrl.task_id=t.id
LEFT JOIN hidata_common.open_webhook_deliveries d ON d.generation_id=g.id
WHERE (t.task_type<>'text_to_text' AND
        (m.model_type IN ('image','audio','video','multimodal')
         OR c.family IN ('image','audio','video','multimodal')
         OR t.task_type ~ '(^|_)(image|audio|video)(_|$)'))
   OR jsonb_path_exists(t.input_files,
        '$[*] ? (@.file_type == "image" || @.file_type == "audio" || @.file_type == "video")')
   OR (c.family='multimodal' AND c.profile='native_tx_v1'
       AND c.operation IN ('understand_image','understand_audio','understand_video'))
   OR EXISTS (SELECT FROM hs_mm.io_items i
              WHERE i.request_id=q.id AND i.accepted_at=q.created_at AND i.modality IN ('image','audio','video'));
COMMENT ON VIEW hs_mm_observe.media_requests IS 'hispeed/media-read/v1/media_requests';
