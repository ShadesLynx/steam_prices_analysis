-- Separate application database for Metabase's own metadata (users, questions, dashboards).
-- Kept apart from steam_dw so the warehouse only contains analytical data.
CREATE DATABASE metabase_app;
