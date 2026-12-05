# Deploying the demo (Render + Supabase, free tiers)

One Docker container runs the app, the dashboard and OPA; Supabase hosts Postgres.

## 1. Database (Supabase)

1. Create a project and save the database password.
2. In the SQL editor, run `deploy/supabase_schema.sql`.
3. Under **Connect**, copy the **Session pooler** connection string and append
   `?sslmode=require`. This is `DATABASE_URL`.
4. Optional, to show existing local runs (synthetic data only):

   ```bash
   docker exec governance-db pg_dump -U governance -d governance_db \
     --data-only --inserts -t runs -t audit_events > seed.sql
   docker run --rm -i postgres:17 psql "$DATABASE_URL" -v ON_ERROR_STOP=1 < seed.sql
   ```

## 2. Web service (Render)

1. **New → Blueprint**, pick this repository (`render.yaml`).
2. Enter `DATABASE_URL`, `OPENAI_API_KEY` and `ADMIN_EMAILS`. Leave the Google
   values blank for now. Note the service URL.

## 3. Google sign-in

1. In Google Cloud Console, configure the OAuth consent screen (External; scopes
   `openid`, `email`, `profile`) and publish it, or only listed test users can sign in.
2. Create an **OAuth client ID** of type **Web application** with the redirect URI
   `https://<your-service>.onrender.com/auth/callback`.
3. Put `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` into Render and redeploy.

## 4. Check it

- `/` loads without signing in; `/dashboard` asks you to sign in.
- Your admin account sees **Submit request** and **Visitors**.
- A second, non-admin account can browse but cannot submit or resolve.

## Limits worth knowing

- Render's free service sleeps when idle, so the first visit is slow.
- Supabase pauses a free project after about a week without activity.
- The container's disk is temporary. Chain anchors written by runs submitted on
  the hosted app are lost on restart or redeploy and are **not** published to the
  `anchors` branch. Only anchors committed to the repository can be verified there.
- `ANCHOR_GIT_TOKEN` is deliberately not set on the host: the machine holding the
  database credentials must not also be able to write the anchor.
- No rate limiting. Only admins can trigger OpenAI calls; set a spend limit anyway.
- Visitor analytics stores name, email and daily page-view counts. No IP addresses.
