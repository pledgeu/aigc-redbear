-- One named index per fresh psql session, never inside BEGIN or psql -1.
\set ON_ERROR_STOP on
\ir _guard.sql

-- Leave valid equivalent indexes alone even if installed with another name.
SELECT NOT EXISTS (
  SELECT FROM pg_temp.hsmm_choice c
  JOIN pg_index i ON i.indrelid = to_regclass('hidata_common.' || c.tbl)
  JOIN pg_class x ON x.oid = i.indexrelid
  WHERE i.indisready AND i.indisvalid AND i.indislive
    AND pg_get_indexdef(i.indexrelid) =
        format('CREATE INDEX %I ON hidata_common.%I USING btree %s', x.relname, c.tbl, c.spec)
) AS create_needed
\gset
\if :create_needed
  -- No IF NOT EXISTS. A concurrent name collision must abort before marking ownership.
  SELECT format('CREATE INDEX CONCURRENTLY %I ON hidata_common.%I USING btree %s', idx, tbl, spec)
  FROM pg_temp.hsmm_choice
  \gexec

  DO $mark$
  DECLARE item record;
  BEGIN
    SELECT * INTO STRICT item FROM pg_temp.hsmm_check WHERE matches AND mark IS NULL;
    EXECUTE format('COMMENT ON INDEX hidata_common.%I IS %L', item.idx, item.expected);
    IF NOT EXISTS (SELECT FROM pg_temp.hsmm_check WHERE matches AND mark = expected) THEN
      RAISE EXCEPTION 'Index verification failed';
    END IF;
  END $mark$;
  SELECT idx, existing, mark, pg_relation_size(existing) AS bytes FROM pg_temp.hsmm_check;
\else
  \echo 'Equivalent index present. Skipped without changing its marker.'
\endif
