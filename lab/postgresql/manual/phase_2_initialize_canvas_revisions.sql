-- 第二阶段：为 app 中现有画布初始化不可变版本 1。
-- 只能由管理员在 app 手工执行。
-- 脚本可重复执行；已存在的 (canvas_id, revision_no) 不会重复插入。

SELECT current_database() AS must_be_app;

SELECT
    (SELECT count(*) FROM hidata_canvas.canvases) AS canvas_count,
    (SELECT count(*) FROM hidata_canvas.canvas_revisions) AS revision_count,
    (
        SELECT count(*)
        FROM hidata_canvas.canvases AS canvas
        WHERE NOT EXISTS (
            SELECT 1
            FROM hidata_canvas.canvas_revisions AS revision
            WHERE revision.canvas_id = canvas.id
              AND revision.revision_no = canvas.revision
        )
    ) AS missing_current_revision_count;

-- 确认数据库名和上面的数量后，再单独执行以下事务。
BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';

DO $$
BEGIN
    IF current_database() <> 'app' THEN
        RAISE EXCEPTION
            '拒绝执行：当前数据库是 %，目标必须是 app',
            current_database();
    END IF;
END
$$;

LOCK TABLE hidata_canvas.canvases IN SHARE ROW EXCLUSIVE MODE;

INSERT INTO hidata_canvas.canvas_revisions (
    canvas_id,
    revision_no,
    schema_version,
    document,
    document_sha256,
    source_type,
    source_snapshot_id,
    created_by,
    created_at
)
SELECT
    canvas.id,
    canvas.revision,
    canvas.schema_version,
    jsonb_build_object(
        'canvas_no', canvas.canvas_no,
        'title', canvas.title,
        'description', canvas.description,
        'schema_version', canvas.schema_version,
        'nodes', canvas.nodes,
        'edges', canvas.edges,
        'viewport', canvas.viewport,
        'metadata', canvas.metadata,
        'cover_url', canvas.cover_url,
        'cover_file_id', canvas.cover_file_id,
        'node_count', canvas.node_count,
        'edge_count', canvas.edge_count,
        'status', canvas.status
    ),
    NULL,
    'migration',
    NULL,
    canvas.user_id,
    canvas.updated_at
FROM hidata_canvas.canvases AS canvas
ON CONFLICT (canvas_id, revision_no) DO NOTHING;

COMMIT;

-- 执行后验收：预期两个异常数均为 0。
SELECT
    (SELECT count(*) FROM hidata_canvas.canvases) AS canvas_count,
    (SELECT count(*) FROM hidata_canvas.canvas_revisions) AS revision_count,
    (
        SELECT count(*)
        FROM hidata_canvas.canvases AS canvas
        WHERE NOT EXISTS (
            SELECT 1
            FROM hidata_canvas.canvas_revisions AS revision
            WHERE revision.canvas_id = canvas.id
              AND revision.revision_no = canvas.revision
        )
    ) AS missing_current_revision_count,
    (
        SELECT count(*)
        FROM hidata_canvas.canvases AS canvas
        JOIN hidata_canvas.canvas_revisions AS revision
          ON revision.canvas_id = canvas.id
         AND revision.revision_no = canvas.revision
        WHERE revision.document->>'canvas_no' IS DISTINCT FROM canvas.canvas_no
           OR revision.document->>'title' IS DISTINCT FROM canvas.title
           OR revision.document->'nodes' IS DISTINCT FROM canvas.nodes
           OR revision.document->'edges' IS DISTINCT FROM canvas.edges
           OR revision.document->'viewport' IS DISTINCT FROM canvas.viewport
    ) AS mismatched_current_revision_count;
