"""Authentication routines for revision 0001. Private relations grant no table access to the runtime role."""

AUTH_SQL = (
    """
    CREATE FUNCTION industrial.request_identity()
    RETURNS TABLE(organization_id uuid, user_id uuid, access_role text, display_name text)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog
    AS $$
      SELECT s.organization_id, s.user_id, m.role::text, u.name::text
      FROM industrial.sessions s
      JOIN industrial.memberships m USING (organization_id, user_id)
      JOIN industrial.users u ON u.id = s.user_id
      WHERE s.digest = current_setting('pusula.session_digest', true)
        AND s.expires_at > now() AND m.active AND u.active
    $$
    """,
    """
    CREATE FUNCTION industrial.issue_demo_session(login text, secret text, token_digest text)
    RETURNS boolean
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog
    AS $$
    DECLARE
      account record;
    BEGIN
      SELECT u.id AS user_id, m.organization_id, u.password_hash INTO STRICT account
      FROM industrial.users u JOIN industrial.memberships m ON m.user_id = u.id
      WHERE u.username = login AND u.active AND u.demo AND m.active;
      IF length(token_digest) <> 64 OR
          industrial.crypt(secret, account.password_hash) IS DISTINCT FROM account.password_hash THEN
        RETURN false;
      END IF;
      DELETE FROM industrial.sessions WHERE user_id = account.user_id AND expires_at <= now();
      INSERT INTO industrial.sessions(digest, organization_id, user_id, expires_at)
        VALUES (token_digest, account.organization_id, account.user_id, now() + interval '8 hours');
      RETURN true;
    EXCEPTION WHEN no_data_found OR too_many_rows THEN
      RETURN false;
    END
    $$
    """,
    """
    CREATE FUNCTION industrial.end_session()
    RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog
    AS $$
      DELETE FROM industrial.sessions WHERE digest = current_setting('pusula.session_digest', true)
    $$
    """,
    """
    CREATE FUNCTION industrial.take_rate(bucket_key text, maximum integer)
    RETURNS boolean
    LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog
    AS $$
      INSERT INTO industrial.rate_limits AS rl (bucket, hits, expires_at)
      VALUES (bucket_key, 1, now() + interval '60 seconds')
      ON CONFLICT (bucket) DO UPDATE SET
        hits = CASE WHEN rl.expires_at <= now() THEN 1 ELSE LEAST(rl.hits + 1, maximum + 1) END,
        expires_at = CASE WHEN rl.expires_at <= now() THEN excluded.expires_at ELSE rl.expires_at END
      RETURNING hits <= maximum
    $$
    """,
)

SIGNATURES = (
    "request_identity()",
    "issue_demo_session(text,text,text)",
    "end_session()",
    "take_rate(text,integer)",
)
