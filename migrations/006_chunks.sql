-- Chunks are saved before they are embedded, so the embedding starts empty.
ALTER TABLE chunks ALTER COLUMN embedding DROP NOT NULL;
ALTER TABLE chunks ADD COLUMN page_end integer;
ALTER TABLE chunks ADD COLUMN heading text[] NOT NULL DEFAULT '{}';
-- Documents read before this have no chunks: process them again.
UPDATE documents SET status = 'pending', error = NULL WHERE status <> 'failed';
DELETE FROM jobs WHERE document_id IN (SELECT id FROM documents WHERE status = 'pending');
INSERT INTO jobs (document_id, kind) SELECT id, 'plan' FROM documents WHERE status = 'pending';
