# Architecture

One process, three surfaces and one database. Nothing else runs beside it: no broker, no worker process, no scheduler daemon.

## The flow of a request

FastAPI route inspection uses `iter_route_contexts` so nested router prefixes remain visible.
Database dependencies use function scope and release their sessions before sending the completed
response. Pydantic validates both Python field names and their camelCase aliases explicitly.

```
routes/  ->  schemas/  ->  services/  ->  models/
   |            |             |              |
 HTTP        validation    business        table
             and shape      rules
```

Every request walks the same way, and no layer skips the next.

| Layer | What it does | What it never does |
| --- | --- | --- |
| `routes/` | receives, delegates, answers a schema | hold a business rule |
| `schemas/` | validates and renames between camelCase and snake_case | touch the database |
| `services/` | the rules, with a subfolder per mechanism made of several classes — access rules, gateways, social sign-in, reporting | know about HTTP, raise `HTTPException`, read a header |
| `models/` | columns, indexes and relationships | carry behaviour |

## The folders

| Folder | What it holds |
| --- | --- |
| `commands/` | every command, one module each, run as `uv run manage.py <command>` |
| `config/` | one file per environment, stage and production both deriving from development |
| `enums/` | the closed sets of the domain |
| `helpers/` | what every module shares, with a subfolder per surface — API, auth, database, errors, middleware, management, site — and per provider family |
| `jobs/` | the scheduled work, one `<Name>Job` class per module, declared on the queue |
| `locale/` | `en.json`, `pt.json` and `es.json`, the words the API and the site answer with |
| `models/` | the tables |
| `routes/` | the HTTP surface, one `<name>_routes.py` per group, with `routes/site/` rendering pages instead of JSON |
| `schemas/` | the Pydantic shapes in and out |
| `services/` | the rules, with a subfolder per mechanism made of several classes — access rules, gateways, social sign-in, reporting |
| `templates/` | the Jinja templates of the site and of every email |
| `webapps/` | the two front-end packages, each with its own npm |

## One file per class

Every application class and enum has a module named after it in Python's `snake_case`. A product is
`models/product.py`, its read schema is `schemas/product_schema.py` and its business service is
`services/product_service.py`. Imports name the defining module directly.

Every function lives in a class. A helper is a `<Name>Helper` of static methods in `<name>_helper.py`,
the hand-written endpoints of a module are static methods of `<Name>Routes`, a site page group is
`<Name>Pages` and a job is `<Name>Job`. What stays loose in a module is never a function: a constant, a
singleton, a router, an annotated alias or a `PROVIDERS` map. Environment derivation is `EnvironmentHelper`
and upload defaults are `UploadHelper`. Package initializers stay empty. The explicit `models/registry.py` imports every mapped model.

Routes remain grouped by HTTP surface, with one `Command` per file under `commands/`. Each Vue
component and view has its own file. URLs, enum values and JavaScript file names use dashes.

## Two surfaces over one table

The admin edits records and the site and the apps consume content, so they read the same table through different schemas:

| Reader | Schema | What it carries |
| --- | --- | --- |
| admin | `ProductSchema` | the raw columns, with `image` as a storage key |
| client | `CatalogProductSchema` | `imageUrl` already resolved, the name of the currency its credits fall in, plus `owned` |

The card the site draws and the one an application reads are the same, built once by `CatalogEntrySchema.of`, so a
field added to it reaches both.

A client never receives a storage key. It receives an address.

Every resource a client reads carries a random UUID. The autoincrementing key stays what relationships and
admin routes are built on, and the UUID is the name a client is allowed to keep and hand back — counting a
banner view is one, and a sequential id there would say how many of them exist.

## The assembled-answer cache

What is kept is the assembled answer — the map or the list after storage keys, relations and the language
asked for have already become what a page or an endpoint serves. A hit therefore skips all the work that
built it, rather than replaying a handful of cached query results.

Development leaves the cache off. Stage and production keep entries in the application database through
[Cachefy](https://github.com/paulocoutinhox/cachefy), shared by every process, and a store that cannot be
reached is a miss rather than an error. Keys include the surface, tenant, language and every address or search term that changes the
answer. Nothing evicts on an admin write: expiry is the only invalidation rule, and the retention job removes
expired rows.

## The CRUD factory

Most of what a resource needs comes from declaring attributes on a service:

```python
class ProductService(CrudService):
    model = Product
    search_fields = ("slug",)
    text_search_fields = ("name",)
    filter_fields = ("tenant_id", "entitlement_id", "featured", "active")
    ordering_fields = ("id", "name", "slug", "price", "position", "created_at")
    default_ordering = "position"
    relations = ("tenant", "credits_currency")
    label_fields = ("name",)
    file_fields = {"image": UploadPurpose.PRODUCT_IMAGE, "file": UploadPurpose.PRODUCT_FILE}
    position_field = "position"
```

The `helpers/api/crud_helper.py` factory turns that into a list, a lookup and the lookup of one option, a read, three writes and a reorder route.

The `file_fields` declaration maps a column to the purpose it belongs to rather than listing names, which is what says
where a key stored in that column may point. A key naming another purpose is refused.

What is deleted is not that list but what the row **stops mentioning**, and a row mentions a file in
three ways: a key in a column of its own, a link inside markup the panel authors — declared as
`markup_fields` — and the free-form `meta`. Saving a record claims what it mentions and releases what it
mentioned before and no longer does, so a picture taken out of a page goes with the edit. What nothing
ever claimed is left to the orphan sweep.

The `roles` declaration is what says who reaches the resource, and the factory guards every route the declaration
builds with it. It defaults to the administrator, so changing who reaches a whole resource is one line
on the service and never a route at a time.

A deletion the database refuses answers what actually happened. A unique key refused on a write is a
duplicate, and a foreign key refused on a deletion is a row something still points at, so the two carry
different codes:

| What the database refused | What the answer says |
| --- | --- |
| a unique key, on a write | `error.duplicated-record` |
| a foreign key, on a deletion | `error.record-still-referenced` |

## A resource written once per language

`LocalizedService` holds the rule for a resource that exists once per language: the language asked for
wins, the configured `default_language` answers for what it does not have, a tenant's own row outranks the shared one, and a
listing answers exactly one row per key. What the key is comes from `localized_key`.

| Base | Its key | Who uses it |
| --- | --- | --- |
| `TaggedService` | `tag` | content and galleries, reached by an address carrying the tag |
| `PlanService` | `code` | the plan, which is the same subscription sold once per market |

## One contract, one implementation per vendor

Six things here are written the same way: a captcha, a postal code
lookup, a payment gateway, a storage, a mail service and a social sign-in provider. Each is a base class with the
methods a caller needs, a class per vendor, and a `PROVIDERS` map keyed by an enum.

Two rules make that worth having. The first is **when a mistake is caught**: the base is an `ABC` with
abstract methods, and five of the maps build their providers on import, so a vendor class that implements
nothing fails as the process starts rather than inside somebody's request. The storage map holds classes
and builds only the one the environment names, so the suite is what builds the others. The payment gateway is the exception
and uses `__init_subclass__` instead, because its rules are conditional — a gateway that declares itself
queryable owes one more method, and an `ABC` cannot say that.

The second is that **a provider is reached by an index and never by falling through**. `PROVIDERS[enum]`,
not a chain of `if`s ending in one branch that takes whatever nobody classified — that last branch is a
new vendor silently becoming another one. A value added to the enum with no class behind it fails the
suite, which is exactly when you want to hear about it.

Adding a vendor is therefore a class and an enum value. Nothing that calls it changes, and nothing else
has to learn that it exists.

## Talking to somebody else

Every call that leaves this machine carries a deadline. The failure that matters is not a server that is
down — that one refuses at once — but a server that accepts the connection and then says nothing: without
a deadline the caller waits for whatever the client library happened to pick, which is a number nobody
here decided. The captcha and the postal code get five seconds because a form is waiting on them, the
gateway and the reconciliation ten, the checkout fifteen because opening a session is the slowest thing a
vendor does, the mail server fifteen as the only one that does not speak HTTP, and the S3 bucket fifteen
between two reads of one answer.

A guard finds the modules that reach another machine — whatever imports `httpx2`, `authlib.integrations.httpx_client`, `aiosmtplib` or `aioboto3` — and
fails when a client is opened or a message is sent without one, rather than naming the calls it knows
about.

The captcha, postal code and checkout adapters read response bodies through `RemoteHelper.body_of`,
which returns a map or an empty dictionary. Invalid JSON means the captcha refuses, the postal code is
not found or checkout refuses to open a session.

RevenueCat snapshots and social identity responses use strict validation. An invalid customer snapshot
cannot prove that purchases disappeared, and an invalid social response cannot prove an identity.
Neither is converted to an empty account. RevenueCat validates both purchase collections and purchase
dates before reconciliation can change access.

Database engines hide bound SQL parameters in logs and statement exceptions. Recovery tokens, password
hashes and queued email context must never become diagnostics when a database write fails.

## A body this process reads whole

Reading a whole body into memory is how one request takes a node down rather than many, and the rate
limiter counts requests. `helpers/middleware/body_limit.py` is a middleware, mounted closest to the router so every other middleware wraps its refusal, that refuses a body past
`request_max_bytes` with a 413 — by its declared length where it has one, and by counting the bytes as they
arrive where it does not.

A multipart body at an address that takes a file is measured against `upload_max_bytes` instead, with or
without a declared length — the form is read before any guard of the route runs, so such an address is
bounded even for a caller with no account. That exemption holds only at an
address that actually takes a file, which is read
off the application by looking for an `UploadFile` in the signature of every route. The content type is
what the caller chose to send, so it never decides whether a body is measured: a sign-in wearing
`multipart/form-data` would otherwise be exempt and read whole into memory.

An upload never sits in memory: it streams to a spooled file and answers to the ceiling of its purpose.

## A number a caller typed

A number larger than a column holds is not refused by the database: it overflows inside the driver and
becomes a 500. The ceiling of each column width is declared once, beside the identifier type, and every
place a number comes in reads one of them — the identifier in the path, a filter on the query string, the
`offset` of any listing, the page number of a listing of the site, and every integer a write carries in
its body.

The body is the one that hurts most, because SQLite holds whatever it is handed: a `position` past what a
32-bit column keeps passes the whole suite here and answers out of range on MySQL, in production, on a
screen nobody tested again. So the bound is the width of the column and never a number somebody picked,
and a trap compiles every table in the MySQL dialect to check each field against the column it lands in.

## What costs cpu does not run on the loop

An async process has one loop, and whatever holds it holds everybody's request. What matters is not the
total work but how long the loop stands still: while it computes, the health probe, the page and the API
read all wait behind it.

| What | Where it runs | Why |
| --- | --- | --- |
| the argon2 of a sign in | the four threads of the `hashing` pool | a hash is tens of milliseconds of cpu that an unrelated request would otherwise wait out |
| reading the zone database | a constant read once | it never changes while the process lives, and reading it per call held every `/api/meta` and every timezone a schema validated |

Measuring hashing throughput is the wrong question. The hash does not need to be faster — everything else
needs to keep running.

## A listing reads its rows once

A listing reads everything it draws in one query and never one query per row. The photos of the galleries
a tenant offers are read for all of them at once and grouped, on the site and on the API alike — the same
defect fixed on one side and left on the other is worse than not fixing it, because whoever reads the
fixed side believes the rule holds everywhere.

## Which peers may speak for a client

A forwarded header is worth exactly what the connection carrying it is. `--proxy-headers` on its own
trusts the loopback and nothing else, so behind a reverse proxy in a container beside it, nothing is
trusted and the client address breaks quietly: the per-IP rate limit collapses into one shared bucket,
where a single caller spends everybody's budget, and reCAPTCHA is told the address of the proxy. Absolute
addresses are unaffected, because every one of them comes from the declared `site.scheme` and domain and
never from the request.

The `trusted_proxies` setting lives where configuration lives, and the entrypoint reads it from the very
configuration the process loads. Trusting `*` is only ever correct where the application port is not
published, because a published port lets anyone forge the header and the limit stops existing.

## What one call is called

The `helpers/middleware/tracing_helper.py` module reads the `X-Request-Id` a caller or a proxy already set, or mints one, keeps it in
a context variable and returns it on the answer. Every log line carries it, and every audit row written
in the panel keeps it beside what was done — which is how a webhook, a delivery and an email that came
from one call are read together instead of hunted for.

A name this cannot carry is replaced rather than passed on, because it reaches a log line as it was
written.

## Who changed what

The CRUD factory writes to `system_log`, in the `admin` category, who created, edited, deleted and
reordered which records. It is one place for all 34 resources, because the factory is one place.

Nothing from the body reaches the record: a payload carries passwords and gateway secrets, and an audit
trail is read by more people than the form was.
