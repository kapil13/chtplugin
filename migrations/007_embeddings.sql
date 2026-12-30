ALTER TABLE chunks ADD COLUMN embed_model text;
-- Documents that were ready without embeddings are not ready any more.
INSERT INTO jobs (document_id, kind)
SELECT d.id, 'embed' FROM documents d
WHERE d.status = 'ready' AND EXISTS (SELECT 1 FROM chunks c WHERE c.document_id = d.id AND c.embedding IS NULL)
ON CONFLICT DO NOTHING;
UPDATE documents SET status = 'processing'
WHERE id IN (SELECT document_id FROM jobs WHERE kind = 'embed' AND status = 'pending');
