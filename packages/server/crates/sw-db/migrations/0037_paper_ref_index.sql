-- Bounded per-world usage and safe orphan reclamation.
CREATE INDEX paper_revision_objects_by_digest ON paper_revision_objects(world_id,digest);
