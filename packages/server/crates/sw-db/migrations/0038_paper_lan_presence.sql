-- Opt-in, short-lived private LAN announcement. Not an Internet gateway.
CREATE TABLE paper_lan_presence (
 world_id TEXT PRIMARY KEY REFERENCES paper_workspaces(world_id) ON DELETE CASCADE,
 host_uuid TEXT NOT NULL,
 runtime_epoch INTEGER NOT NULL,
 address TEXT NOT NULL,
 java_port INTEGER NOT NULL CHECK(java_port BETWEEN 1024 AND 65535),
 bedrock_port INTEGER CHECK(bedrock_port BETWEEN 1024 AND 65535),
 expires_ms INTEGER NOT NULL
);
