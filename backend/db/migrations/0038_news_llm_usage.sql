-- 0038: the news LLM's daily call counter gets its own table.
--
-- 0037 meant to create `llm_usage (day, provider, calls)`, but 0008 already
-- has a table of that name (the chatbot's token ledger), so its
-- CREATE TABLE IF NOT EXISTS did nothing and left that table as it was - its
-- RLS, policy and grants were already the ones 0037 re-applied. The counter
-- news/llm.py keeps lives here instead.

CREATE TABLE IF NOT EXISTS news_llm_usage (
    day      DATE NOT NULL,
    provider TEXT NOT NULL,
    calls    INT NOT NULL DEFAULT 0,
    PRIMARY KEY (day, provider)
);

DO $$
DECLARE
    r TEXT;
BEGIN
    FOR r IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated') LOOP
        EXECUTE format('REVOKE ALL ON TABLE public.news_llm_usage FROM %I', r);
    END LOOP;
    ALTER TABLE public.news_llm_usage ENABLE ROW LEVEL SECURITY;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'giridih_app') THEN
        GRANT SELECT ON public.news_llm_usage TO giridih_app;
        DROP POLICY IF EXISTS giridih_app_all ON public.news_llm_usage;
        CREATE POLICY giridih_app_all ON public.news_llm_usage TO giridih_app
            USING (true) WITH CHECK (true);
    END IF;
END
$$;
