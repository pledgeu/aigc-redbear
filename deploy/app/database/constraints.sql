-- Extra cross-service constraints for integer identifiers shared across schemas.
-- Field constraints and ORM indexes are created by Django.
ALTER TABLE hidata_canvas.canvases
    ADD FOREIGN KEY (user_id) REFERENCES hidata_common.users(id),
    ADD FOREIGN KEY (cover_file_id) REFERENCES hidata_common.files(id) ON DELETE SET NULL;
ALTER TABLE hidata_canvas.canvas_revisions
    ADD FOREIGN KEY (created_by) REFERENCES hidata_common.users(id);
ALTER TABLE hidata_canvas.canvas_task_links
    ADD FOREIGN KEY (generation_task_pk) REFERENCES hidata_ai.generate_tasks(id);
ALTER TABLE hidata_canvas.canvas_asset_links
    ADD FOREIGN KEY (asset_id) REFERENCES hidata_common.user_assets(id);

ALTER TABLE hidata_common.personal_invitations ADD CHECK (inviter_id <> user_id);
ALTER TABLE hidata_common.showcase_projects
    ADD CHECK (project_type = 'canvas'),
    ADD CHECK (status IN ('pending', 'published', 'rejected', 'offline'));
ALTER TABLE hidata_common.showcase_project_remixes
    ADD CHECK (status IN ('pending', 'processing', 'succeeded', 'failed'));
CREATE INDEX idx_showcase_public ON hidata_common.showcase_projects(status, published_at DESC);
CREATE INDEX idx_showcase_remix_recovery ON hidata_common.showcase_project_remixes(status, updated_at);
CREATE INDEX idx_showcase_resources_snapshot ON hidata_common.showcase_snapshot_resources(snapshot_id);
