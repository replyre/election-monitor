-- 0037: news in two portions - the reader's area and India - with LLM briefings.
--
-- Additive only: every existing column, constraint meaning and endpoint keeps
-- working. What changes:
--
--   news_source.category   'local' (a constituency's own places), 'state'
--                          (Jharkhand politics) or 'national' (Parliament and
--                          national politics). National sources skip the
--                          Jharkhand filter in news/crawl_rss.py.
--   news_item.scope        may now be 'national' as well as 'ac' / 'state'.
--   news_item.llm_model    'provider:model' of the LLM that labelled the item,
--                          so labels made on a free test key can be told apart
--                          from (and re-run on) a paid model later.
--   news_brief             the "main points" briefings news/brief.py writes:
--                          one row per portion (and constituency) per run.
--   llm_usage              calls per provider per day, for the daily cap the
--                          free tier needs (news/llm.py).

ALTER TABLE news_source
    ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'state'
        CHECK (category IN ('local', 'state', 'national'));

-- The feeds that search for a constituency's own places.
UPDATE news_source SET category = 'local'
WHERE name IN ('Google News - Giridih (hi)', 'Google News - Giridih (en)',
               'Google News - Pirtand', 'Google News - Parasnath Madhuban',
               'Google News - Giridih bypoll', 'Google News - Giridih bypoll (en)',
               'Google News - Giridih MLA (hi)', 'Google News - Gandey (hi)',
               'Google News - Dumri (hi)', 'Google News - Tundi (hi)',
               'Google News - Silli (hi)', 'Google News - Kanke (hi)');

ALTER TABLE news_item DROP CONSTRAINT IF EXISTS news_item_scope_check;
ALTER TABLE news_item ADD CONSTRAINT news_item_scope_check
    CHECK (scope IN ('ac', 'state', 'national'));

ALTER TABLE news_item ADD COLUMN IF NOT EXISTS llm_model TEXT;

CREATE TABLE IF NOT EXISTS news_brief (
    brief_id     SERIAL PRIMARY KEY,
    portion      TEXT NOT NULL CHECK (portion IN ('ac', 'state', 'national')),
    ac_id        INT REFERENCES ac(ac_id),
    generated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    window_from  DATE NOT NULL,
    window_to    DATE NOT NULL,
    -- [{headline_hi, headline_en, why_hi, why_en, news_ids: [..]}, ...]
    points       JSONB NOT NULL,
    item_count   INT NOT NULL,
    input_hash   TEXT NOT NULL,
    model        TEXT NOT NULL,
    CHECK ((portion = 'ac') = (ac_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS news_brief_latest_idx
    ON news_brief (portion, ac_id, generated_at DESC);

CREATE TABLE IF NOT EXISTS llm_usage (
    day      DATE NOT NULL,
    provider TEXT NOT NULL,
    calls    INT NOT NULL DEFAULT 0,
    PRIMARY KEY (day, provider)
);

-- Same lock-down 0026 and 0032 gave every other table: nothing for Supabase's
-- anon/authenticated roles, row-level security on, and the API role's
-- pass-through policy. The API only reads these.
DO $$
DECLARE
    t TEXT;
    r TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['news_brief', 'llm_usage'] LOOP
        FOR r IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated') LOOP
            EXECUTE format('REVOKE ALL ON TABLE public.%I FROM %I', t, r);
        END LOOP;
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'giridih_app') THEN
            EXECUTE format('GRANT SELECT ON public.%I TO giridih_app', t);
            EXECUTE format('DROP POLICY IF EXISTS giridih_app_all ON public.%I', t);
            EXECUTE format('CREATE POLICY giridih_app_all ON public.%I TO giridih_app '
                           'USING (true) WITH CHECK (true)', t);
        END IF;
    END LOOP;
    FOR r IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated') LOOP
        EXECUTE format('REVOKE ALL ON SEQUENCE public.news_brief_brief_id_seq FROM %I', r);
    END LOOP;
END
$$;
