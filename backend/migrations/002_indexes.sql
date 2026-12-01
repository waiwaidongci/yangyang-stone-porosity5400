CREATE INDEX datasets_recent ON datasets (created_at DESC, id DESC);
CREATE INDEX runs_recent ON runs (created_at DESC, id DESC);
CREATE INDEX runs_dispatch ON runs (state, created_at, id) WHERE state IN ('queued','running');
CREATE INDEX runs_lineage ON runs (dataset_id, created_at DESC);
CREATE INDEX audit_resource ON audit_events (resource, id DESC);
