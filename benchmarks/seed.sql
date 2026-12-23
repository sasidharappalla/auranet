BEGIN;
SELECT setseed(0.42);
INSERT INTO users (username, email, password_hash)
SELECT 'user'||i, 'user'||i||'@example.test', 'x' FROM generate_series(1,2000) i;
CREATE TEMP TABLE u AS SELECT id, row_number() over () n FROM users;
CREATE TEMP TABLE c AS SELECT id, row_number() over () n FROM communities;
INSERT INTO posts (user_id, community_id, title, body, created_at)
SELECT u.id, c.id, 'Post number '||g.i||' about '||(ARRAY['desk','cat','jacket','ramen','sunset','meme'])[g.cn],
       repeat('Some body text for this post. ', 5), now() - (random()*30 || ' days')::interval
FROM (SELECT i, 1+floor(random()*2000)::int un, 1+floor(random()*6)::int cn FROM generate_series(1,10000) i) g
JOIN u ON u.n=g.un JOIN c ON c.n=g.cn;
CREATE TEMP TABLE p AS SELECT id, row_number() over () n FROM posts;
-- power() skews votes and comments toward a few popular posts, like a real feed
INSERT INTO votes (user_id, post_id, vote_direction)
SELECT u.id, p.id, CASE WHEN g.r<0.85 THEN 1 ELSE -1 END
FROM (SELECT 1+floor(random()*2000)::int un, 1+floor(10000*power(random(),2))::int pn, random() r FROM generate_series(1,230000)) g
JOIN u ON u.n=g.un JOIN p ON p.n=g.pn ON CONFLICT DO NOTHING;
INSERT INTO comments (user_id, post_id, content)
SELECT u.id, p.id, 'A comment with a sentence or two of text in it.'
FROM (SELECT 1+floor(random()*2000)::int un, 1+floor(10000*power(random(),2))::int pn FROM generate_series(1,50000)) g
JOIN u ON u.n=g.un JOIN p ON p.n=g.pn;
UPDATE posts SET score = s.v FROM (SELECT post_id, sum(vote_direction) v FROM votes GROUP BY 1) s WHERE s.post_id=posts.id;
COMMIT;
ANALYZE;
SELECT (SELECT count(*) FROM users) users,(SELECT count(*) FROM posts) posts,(SELECT count(*) FROM votes) votes,(SELECT count(*) FROM comments) comments,
 (SELECT max(n) FROM (SELECT count(*) n FROM comments GROUP BY post_id) x) max_comments_on_a_post;
