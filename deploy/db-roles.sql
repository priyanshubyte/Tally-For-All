\set pgpass `echo "$POSTGRES_PASSWORD"`
ALTER USER postgres WITH PASSWORD :'pgpass';
ALTER USER supabase_auth_admin WITH PASSWORD :'pgpass';
