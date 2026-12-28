-- 只核对目录，不读取密钥、用户或历史任务内容。指纹按列名、PG 类型和 NULL 约束计算。
-- 本文件用于首次安装。输出不同于 f9738954 的表名即停止，单独复核差异。
BEGIN READ ONLY;
SET LOCAL search_path=pg_catalog,pg_temp;
SET LOCAL statement_timeout='30s';
DO $$
DECLARE diffs text;
BEGIN
    IF current_setting('server_version_num')::int < 160000
       OR (SELECT array_agg(version) FROM public.hispeed_schema_version) IS DISTINCT FROM ARRAY[1]
       OR to_regnamespace('hs_mm') IS NOT NULL
    THEN RAISE EXCEPTION 'Expected unextended HiSpeed standalone v1 on PG 16+'; END IF;
    WITH expected(tbl,signature) AS (VALUES
        ('admin_permissions','d8ae97bbc34ed6a94693e10fbb832ff0'),
        ('ai_models','6ae6edf8e192d58802ee0bd09344f011'),
        ('ai_providers','c4b8cf0a23b2a14d38056dc55d37c68c'),
        ('auth_sessions','52b976fc5376fd916a6f5e7ba64b9dfd'),
        ('files','df0a6052446278f899209ec0d1910974'),
        ('generate_task_outputs','8f737fc42c1200df35e0d01512e1c548'),
        ('generate_tasks','19aeb4e5a1c6b81e076b1b16ca76b6e2'),
        ('login_guards','aa6ae6b636811f8e8dce70c3a7e5d46d'),
        ('open_api_key_budgets','e409f4e87aedef004d1e02350306d895'),
        ('open_api_keys','770603ee67506ac59d417a3061a3de1e'),
        ('open_application_files','24b527a722abc943d823753e78fe636e'),
        ('open_applications','9e2a0b99b085e5dc86fdd76a9b4e75e6'),
        ('open_generations','f83084ff62be142efdb06ba7162bcc36'),
        ('open_image_connections','7cd21e6e1f2ff2822e3ccf41589438e7'),
        ('open_media_connections','2bd623aa93f6c4a44ec0a85c34789318'),
        ('open_model_publication_versions','471994ff36e02c930f524179dfa81e1c'),
        ('open_model_publications','04bc7da3b341e8c43ec3e1db0e4f93ea'),
        ('open_webhook_configs','9833aec8ddf231971f4dc023f5825026'),
        ('open_webhook_deliveries','06f5139141d3700765dc75abb3843386'),
        ('operation_logs','d30007c0869351f550327a18dd483922'),
        ('orders','44dc7ac4364384f7fe111c946342af9d'),
        ('payments','bfec9ddff984018d3354834d4f6ed70a'),
        ('phone_identities','4ef9250ca5d727f983a907ba0ad0c681'),
        ('plans','9277ad11b7be9846e8960c667409be86'),
        ('point_transactions','fcb74447c1d46e11c267eaa12eba34fc'),
        ('provider_balance_accounts','14add9b88ee1580d22d40c5d687df0f7'),
        ('provider_balance_calls','49d8d67d8438862317275ab4f2832f4f'),
        ('provider_balance_transactions','caac8ecb1023ba0df7f9d7da512735c8'),
        ('system_configs','b1c7ca5e7eb3adfb9d124eb6e6150ec7'),
        ('user_point_accounts','e8d64a57d6c7eba6808a0452cba35449'),
        ('user_profiles','998b5bef9abf4e015ef6ae246017d137'),
        ('user_subscriptions','9c9d5d86bd328683c3a15d573ca68efd'),
        ('users','68b90d79ca6e6b964f178e0fe3acb6db')
    ), actual AS (
       SELECT c.relname::text, md5(string_agg(a.attname||':'||format_type(a.atttypid,a.atttypmod)||':'||
               a.attnotnull::text,',' ORDER BY a.attname::text COLLATE "C")) AS signature
       FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid
       WHERE c.relnamespace='hidata_common'::regnamespace AND c.relkind='r'
         AND a.attnum>0 AND NOT a.attisdropped GROUP BY c.relname
    )
    SELECT string_agg(tbl,', ' ORDER BY tbl) INTO diffs FROM expected e
        LEFT JOIN actual a ON a.relname=e.tbl WHERE a.signature IS DISTINCT FROM e.signature;
    IF diffs IS NOT NULL THEN RAISE EXCEPTION 'Review column drift on %', diffs; END IF;
    IF EXISTS (SELECT FROM (VALUES
        ('generate_tasks', 'uq_generate_task_user_idempotency_key', 'UNIQUE (user_id, idempotency_key)'),
        ('open_generations', 'uq_open_gen_app_idempotency', 'UNIQUE (application_id, idempotency_digest)'),
        ('open_model_publication_versions', 'uq_open_publication_version', 'UNIQUE (publication_id, version)'),
        ('user_point_accounts', 'ck_hispeed_wallet_nonnegative', 'CHECK (((balance >= 0) AND (frozen_balance >= 0)))')
    ) k(tbl,con,expected) WHERE NOT EXISTS(SELECT FROM pg_constraint
             WHERE conrelid=to_regclass('hidata_common.'||k.tbl) AND conname=k.con AND convalidated
               AND pg_get_constraintdef(oid)=k.expected))
       OR EXISTS(SELECT FROM (VALUES
        ('uq_payment_channel_third_party_trade_no', 'CREATE UNIQUE INDEX uq_payment_channel_third_party_trade_no ON hidata_common.payments USING btree (channel, third_party_trade_no) WHERE (third_party_trade_no IS NOT NULL)'),
        ('uq_payment_order_success', 'CREATE UNIQUE INDEX uq_payment_order_success ON hidata_common.payments USING btree (order_id) WHERE ((status)::text = ''success''::text)'),
        ('uq_point_transaction_related_business', 'CREATE UNIQUE INDEX uq_point_transaction_related_business ON hidata_common.point_transactions USING btree (user_id, transaction_type, related_type, related_id) WHERE (related_id IS NOT NULL)')
       ) i(idx,expected) WHERE NOT EXISTS(SELECT FROM pg_index WHERE indexrelid=to_regclass('hidata_common.'||i.idx)
           AND indisunique AND indisvalid AND indisready AND pg_get_indexdef(indexrelid)=i.expected))
    THEN RAISE EXCEPTION 'Review missing core constraint/index'; END IF;
END $$;
SELECT current_database() AS checked_database, current_setting('server_version') AS checked_version,
       33 AS matched_tables, to_regclass('hispeed_spend.by_key') AS optional_spend_totals,
       to_regclass('hidata_common.hispeed_shadow_postings') AS optional_shadow;
COMMIT;
