# OAuth-connect for MCP servers (brainstorm — DESIGNED)

Status: designed 2026-12-12. Design settled; PH probed live. **Not built.** The parser
fix that makes PH's public surface connect at all (`_mcp_parse_response` + `_first_jsonrpc`)
*is* shipped — this note is only about the login step that sits on top of it.

## Context

dyva is an MCP **client**: `add_mcp_server` connects out to a remote MCP server and borrows
its tools into chat (`_mcp_connect` ~17132, `_mcp_fetch` ~18266, `_mcp_call` ~17163, store in
`user_mcp_servers` ~16057). Everything so far has been **unauthenticated** servers on purpose —
dyva has deliberately never touched an authenticated resource, which is a big part of why it can
live in the open with no real account system.

Product Hunt is the first OAuth-gated server anyone tried. After the parser fix, **discovery
is public** — `initialize` + `tools/list` 200 with the full catalog, including `get_my_account`.
Auth only bites when you actually *call* a gated tool. So OAuth is **lazy**: nothing happens until
a `tools/call` comes back with an auth-needed signal, and only then do we offer a login.

This changes the nature of the product — dyva would hold a user's access token. The whole design
below is about doing that **without** growing a security model dyva doesn't have and doesn't want.

## The stance: trust the user, consent is the only control

The operator was explicit: **all the safeguards are in the trashcan.** No token expiry on dyva's
side, no minimum password length, no auto-wipe on a failed login, no global deauth, no dormant-account
reaping. Keep the refresh token. "The dyva way is trust the user." dyva's identity is already
`userhash = sha256(user + "\x00" + pass)` (`_userhash_from_bag` ~15995) — no account record, the
credential *is* the key, re-derived per request. Anyone with your user+pass is you. That's a feature,
stated out loud, not a bug to paper over. "About as secure as using your pet's name as a password, so
don't do anything stupid."

So the one and only control is **informed consent at login time**. Before dyva ever emits an authorize
link it shows this, verbatim, with the server's real function list spliced in:

```
## dyva is not meant to be secure.
### it claims to be the opposite. inherently insecure.

BEFORE you log in, review the list of functions below by the mcp server:
{ list of functions }

After clicking below anyone with your dyva user and pass can do all these as whatever you log in as.

Second thoughts? Just ignore the link.
```

The `{ list of functions }` is the real `tools/list` catalog we already hold from public discovery —
so the scary block is also an honest, specific disclosure of exactly what the token would let someone do.

**Revocation is user-only and manual.** No automatic anything. The user runs `__dyva_auth__:list` /
`__dyva_auth__:clear[:name]` (and `/auth`, `/clear-auth` in the dashboard). That directive is
**user-only — the model never sees it**, intercepted synchronously before any generation, exactly
like `__dyva_info__` (`DYVA_INFO_TAG` ~11085, the pre-completed-job branch ~15350). The model keeps
`add_mcp_server` (connect); it never gets a clear/inspect/list-tokens tool.

## The flow

1. **Trigger (lazy).** A `tools/call` comes back needing auth — either HTTP **401 with
   `WWW-Authenticate`**, or (PH's shape) a 200 JSON-RPC `result` with `isError:true` and
   `_meta["mcp/www_authenticate"]`. One helper recognizes both.
2. **Discover.** Walk the MCP authorization chain: `WWW-Authenticate` → **PRM** (RFC 9728,
   `/.well-known/oauth-protected-resource/...`) → **AS metadata** (RFC 8414 / OIDC, with the
   well-known fallbacks). Refuse unless the AS advertises **S256**.
3. **Register once.** **DCR** (RFC 7591) against the AS as a *public* client
   (`token_endpoint_auth_method: none`); cache the returned `client_id` per-AS and reuse it across
   all users — it's public, not a secret.
4. **Consent + authorize.** PKCE S256 pair, random `state`, build the authorize URL (must carry the
   RFC 8707 `resource` param = canonical server URI), stash a single-use pending-auth record keyed by
   `state`, and return the consent block with the authorize link appended.
5. **Callback.** `GET {BASE_PATH}/mcp/oauth/callback` → verify `state` (single-use), validate `iss`
   *only if* the AS advertised it (PH doesn't), exchange code→token (again with `resource`), store the
   tokens under the userhash, render a plain "connected, close this tab" page.
6. **Use + refresh.** Attach `Authorization: Bearer <token>` (header only, never a query string) on
   calls for that `(userhash, slug)`. On a 401, try **one** refresh (`grant_type=refresh_token`),
   store the new token, retry once. No refresh / refresh fails → surface "reconnect" (re-enter the
   consent flow), **never loop**.

## PH ground truth (captured live 2026-12-12 — the empirical anchor)

- `initialize`, `tools/list` → `200 application/json`, full catalog incl. `get_my_account`. **Public.**
- `tools/call get_my_account` (no token) → `401`,
  `WWW-Authenticate: Bearer error="invalid_token", error_description="Connect your Product Hunt account...",
  resource_metadata="https://mcp.producthunt.com/.well-known/oauth-protected-resource/mcp",
  scope="mcp:account launches:read launches:write ads:read ads:write"`. Body is a JSON-RPC `result`
  with `isError:true` and `_meta["mcp/www_authenticate"]` carrying the same.
- PRM (`/.well-known/oauth-protected-resource/mcp`):
  `{"resource":"https://mcp.producthunt.com/mcp",
  "authorization_servers":["https://www.producthunt.com/mcp/oauth"],
  "scopes_supported":["mcp:account","launches:read","launches:write","ads:read","ads:write"],
  "bearer_methods_supported":["header"]}`
- AS metadata (`https://www.producthunt.com/.well-known/oauth-authorization-server/mcp/oauth`):
  `issuer=https://www.producthunt.com/mcp/oauth`, `authorization_endpoint=.../authorize`,
  `token_endpoint=.../token`, `registration_endpoint=.../register`,
  `code_challenge_methods_supported=["S256"]`, `client_id_metadata_document_supported=true`,
  `grant_types_supported=["authorization_code","refresh_token"]`,
  `token_endpoint_auth_methods_supported=["none"]` (public client, DCR available).

## Where it hooks in the code

- **Discovery/PKCE/DCR/exchange helpers** — new, near `_mcp_fetch` (~18266). Stdlib only
  (`hashlib`/`base64`/`secrets`/`urllib`), no new deps.
- **Token store** — on `user_mcp_servers` (additive nullable `oauth` JSON column, or a sibling table
  keyed `(userhash, slug)`), beside `_mcp_store_*` (~16122), under the existing store lock. Plus an
  in-memory single-use pending-auth map (TTL + bounded, mirror the affinity-map cap).
- **Bearer + refresh** — `_mcp_fetch` gains an optional `access_token`; `_mcp_call` looks up the stored
  token and does the one-shot refresh.
- **Connect flow** — the `add_mcp_server` dispatch (~17044) / `_mcp_call` turn an auth-needed signal into
  the consent block.
- **Callback route** — new `handle_oauth_callback`, registered beside the other MCP routes.
- **`__dyva_auth__` directive** — tag helpers near `DYVA_INFO_TAG` (~11085), synchronous branch beside
  the `__dyva_info__` one (~15350), resolving `_userhash_from_request`.
- **Dashboard** — `/auth` + `/clear-auth` in `SLASH_COMMANDS` (~5314) + dispatch (~5684), label + the
  three summary-skip guards (modelled on `/test-all`). No emoji.

## Open

- **redirect_uri behind the proxy (the one real unknown).** dyva sits behind a reverse proxy at
  `https://9ol.es/11434/`. The callback URL *must* be that external HTTPS address, derived from
  `X-Forwarded-Proto`/`X-Forwarded-Host` (+ `BASE_PATH`), **never** the bind address
  (`0.0.0.0:11434`) — a wrong derivation breaks the whole flow silently. Need to confirm exactly how
  dyva sits behind 9ol.es (path-based proxy? which forwarded headers actually arrive? what `BASE_PATH`
  is at runtime) before trusting the derivation.
- **DCR vs CIMD.** Chose **DCR** (one POST, nothing to host). PH also supports CIMD
  (`client_id_metadata_document_supported:true`) — hosting a client-metadata doc and using its HTTPS URL
  as the `client_id` — which is the forward-compatible fallback for servers with no `registration_endpoint`.
  Worth it only if a second server needs it.
- **Discovery-gated servers.** PH gates at `tools/call`, but some servers 401 on `initialize` itself. The
  trigger + consent should fire from a failed *connect* too, with whatever tool list is known (maybe none).
- **`resource` param discipline.** RFC 8707 `resource` must ride **both** the authorize request and the
  token exchange as the canonical server URI. Easy to drop one and have it half-work.
- **state replay.** Pending-auth entries single-use + TTL'd; a reused/unknown `state` on callback is
  rejected outright.
- Related: [auth-required-hosts.md](auth-required-hosts.md) is the *opposite* case — an honest server we
  **can't** log into (no token, quarantine it). This note is the server we *can*, by choosing to.
