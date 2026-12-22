# Atomic CRM on Astrict

This MIT-licensed distribution is based on [Atomic CRM](https://github.com/marmelab/atomic-crm), preserving its React CRM interface, relational schema and shared access model. Astrict supplies gateway authentication, managed PostgreSQL, S3-compatible file storage and OAuth for the MCP server.

## Deploy

1. Create a private Astrict project with SQL and object-storage credentials. Select a migration-capable SQL credential and a write-capable object credential.
2. Copy the checked-in manifest. Change hostnames and credential paths to match your project. Set the CRM_ADMIN_EMAIL secret to the verified Astrict email of the initial administrator in each environment.
3. Link the checkout with the Astrict CLI, validate the manifest, and deploy. The checked-in manifest pins the public Astrict OCI image by digest. To deploy a custom source build, replace the crm image setting with build: .
4. Sign in at the CRM URL through Astrict. The CRM automatically creates the corresponding account manager record. Other project members are regular CRM users unless a CRM administrator grants the administrator role.
5. On the Users page, an administrator with Astrict project management authority can invite an internal colleague or guest. Pending invitations can be cancelled. Disable CRM access in the user edit form to revoke all web and MCP access while keeping record ownership. Platform membership itself can be removed from Astrict Console.

## MCP

Use the MCP hostname configured in the manifest in any Streamable HTTP MCP client supporting OAuth 2.1. Astrict manages login and consent. The CRM checks the same account and disabled status for MCP calls. Tools list, retrieve, create and update CRM contacts, companies, deals, tasks, notes and tags, summarize the open pipeline and retrieve activity.

## Build and configuration

Build using Docker, which compiles the existing Vite frontend and packages the Python API, PostgREST and MCP server together. The public image is registry-dev.astrict.dev/astrict/atomic-crm:astrict.2 for external pulls, with latest pointing at the same release.

    docker buildx build --platform linux/amd64 --provenance=false --sbom=false \
      --output type=registry,oci-mediatypes=true \
      --tag registry-dev.astrict.dev/astrict/atomic-crm:astrict.2 \
      --tag registry-dev.astrict.dev/astrict/atomic-crm:latest .

Use an authorized Astrict image-publisher credential for the external registry endpoint. The manifest uses the publicly reachable registry-dev.astrict.dev endpoint.

The service is the exclusive trusted gateway to its loopback PostgREST process. It authorizes every API, attachment and user-management request and passes a short-lived internal JWT to PostgREST. Keep web and MCP routes private. Do not expose the container directly to untrusted clients.

Runtime secrets come from Astrict. DATABASE_URL uses the migration credential with TLS verification. DATABASE_POOLED_URL is used for runtime queries and the REST service. The database is initialized transactionally under an advisory lock from adapted upstream declarative SQL. S3 credentials remain server-side. The upstream native Supabase sign-in, signup, reset-password, inbound email webhooks, automatic external avatar lookup and attachment garbage collection are not part of this deployment. Deleted attachment objects may be retained until manually cleaned up. The CRM preserves the upstream shared record access model, including its administrator-only settings and user management. Astrict application permissions are not required.

Upstream source and copyright are retained in LICENSE.md.

This distribution is based on upstream commit 06572fa83cfc4b341a8d8830c7a4fcb6bf0a1f52. The public repository starts from a source snapshot to exclude legacy upstream credentials in Git history.
