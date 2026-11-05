<p align="center">
    <a href="https://github.com/paulocoutinhox/fastkit" target="_blank" rel="noopener noreferrer">
        <img width="420" src="extras/images/logo.png" alt="FastKit">
    </a>
</p>

<p align="center">
  <a href="https://github.com/paulocoutinhox/fastkit/actions/workflows/test.yml"><img src="https://github.com/paulocoutinhox/fastkit/actions/workflows/test.yml/badge.svg" alt="FastKit - Test"></a>
  <a href="https://github.com/paulocoutinhox/fastkit/blob/main/LICENSE.md"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org"><img src="https://img.shields.io/badge/python-3.13%20|%203.14-blue.svg" alt="Python versions"></a>
  <a href="https://fastapi.tiangolo.com"><img src="https://img.shields.io/badge/fastapi-async-009688.svg" alt="FastAPI"></a>
</p>

<p align="center">
A multi-tenant public site, an admin panel and an API, built on FastAPI and served by one process.
</p>

<br>

## 🚀 Project

FastKit is a **website** and an **admin panel** written in FastAPI, with the API your applications talk
to alongside them. One process serves all three, each on its own path: the site at `/`, the panel at
`/admin`, and the API at `/api`.

The site is rendered on the server, so a crawler reads the same page a visitor does. The panel is not
written screen by screen — a resource is a declaration, and the grid, the filters, the forms and who
reaches them all come out of it.

Behind the three is the part every product rewrites anyway: accounts and sessions, tenants, roles, plans
and entitlements, a delivery engine that hands out what a subscription promised, payment gateways,
content, galleries, files and an audit trail.

That is why there is no separate worker, no broker, no scheduler process and no cache server. The queue
and the cache are tables in the same database, so scaling is one more copy of the same image.

## ✨ Features

- [x] Single brand by default, or multi-tenant with shared resources.
- [x] Sign-in identities: email, username, document and phone.
- [x] Optional email-code sign-in and account creation.
- [x] Social sign-in: Google, Apple, Facebook, Instagram, GitHub, LinkedIn, Microsoft and Discord.
- [x] Social account connections on the site and admin.
- [x] Session revocation and account erasure.
- [x] Email verification for sign-up and address changes.
- [x] Subscriptions: plans, entitlements, benefits and recurring delivery.
- [x] Commerce: products, purchases and currency balances.
- [x] Payment gateways: Stripe and RevenueCat.
- [x] Localized content, banners and image galleries.
- [x] Market-specific plans and pricing.
- [x] Server-rendered site with SEO: Open Graph, Twitter cards, JSON-LD, sitemap and robots.
- [x] Languages: English, Portuguese and Spanish.
- [x] Cookie consent and preference management.
- [x] Captcha: image challenges and reCAPTCHA v3.
- [x] File uploads and image processing.
- [x] Storage: filesystem and S3-compatible services.
- [x] Orphan file cleanup.
- [x] Email delivery: SMTP and console.
- [x] Scheduled jobs: [Queuefy](https://github.com/paulocoutinhox/queuefy).
- [x] Caching: [Cachefy](https://github.com/paulocoutinhox/cachefy).
- [x] Databases: SQLite, MySQL and PostgreSQL.
- [x] Request size and pagination limits.
- [x] Liveness and readiness probes.
- [x] Sign-in throttling.
- [x] Audit logs and request tracing.
- [x] Role-based access control.
- [x] Access rules by role and group, for reports and site pages.
- [x] Customisable admin reports with charts, and PDF, Excel and CSV export.
- [x] Encryption key rotation.
- [x] Checkout idempotency.
- [x] Email suppression.
- [x] 100% backend test coverage.

## 📦 Install

```bash
git clone https://github.com/paulocoutinhox/fastkit.git
cd fastkit
uv run manage.py site-deps
uv run manage.py admin-deps
```

The Python side needs no step of its own: `uv run` installs what the lock file pins before it runs anything.

The PDF of a report is drawn by [WeasyPrint](https://weasyprint.org), which needs Pango on the machine.
On macOS, install it with Homebrew and point the dynamic loader at it, or WeasyPrint cannot find the library:

```bash
brew install pango
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib
```

On Debian and Ubuntu, install `libpango-1.0-0`, `libpangoft2-1.0-0` and `libharfbuzz-subset0`. The Docker image already carries them.

## 🧭 The three surfaces

| Surface | Where it answers | What it renders | Session |
| --- | --- | --- | --- |
| Site | `/` | HTML from the server, so a crawler reads what a visitor does | a signed cookie, set on sign in |
| Admin | `/admin` | a Vue app driven by resource definitions, not written screen by screen | a bearer token the browser keeps |
| API | `/api` | JSON in camelCase | a bearer token that never expires on its own |

## 💡 How to use

Fill a local database with everything a developer machine needs, then serve it:

```bash
uv run manage.py seed --yes
uv run manage.py site-build
uv run manage.py admin-build
uv run manage.py start
```

The site answers at `http://localhost:8000`, the admin at `http://localhost:8000/admin` with `admin` /
`admin`, and the API documents itself at `http://localhost:8000/docs`.

A resource is a model, a schema, a service and a definition. No screen is written by hand:

```python
class GalleryService(TaggedService):
    model = Gallery
    roles = EDITING
    search_fields = ("tag",)
    text_search_fields = ("title",)
    filter_fields = ("tenant_id", "language_id", "active")
    ordering_fields = ("id", "title", "tag", "position", "published_at", "created_at")
    default_ordering = "position"
    relations = ("tenant", "language")
    label_fields = ("title",)
    position_field = "position"
    listing_fields = ("position", "id")
    dependents = (Dependent(GalleryPhoto, "gallery_id"),)
```

That declaration is the listing, the filters, the search, the lookup, the ordering, the reordering
route and the admin grid, on both the API and the admin.

## 🧱 The words it uses

| Word | What it means |
| --- | --- |
| **Tenant** | one brand or one customer, and the scope a row belongs to |
| **Plan** | what a subscription is sold as, written once per market |
| **Entitlement** | what a plan grants, named by a code an application gates a feature with |
| **Benefit** | what an entitlement actually hands over: access, credits or a product |
| **Grant** | one delivery of one cycle, made idempotent by a key |
| **Product** | something bought once and owned for good |
| **Purchase** | one payment for one product, opened here and settled by the gateway |
| **Integration** | one payment gateway wired to one tenant |

## ⚙️ Commands

Every command of the project goes through `manage.py`, the way it does in Django:

```bash
uv run manage.py test --coverage   # build both front ends and run the backend suite, at 100% coverage
uv run manage.py test -- -k money  # anything after -- goes to pytest
uv run manage.py admin-test        # the admin suite
uv run manage.py site-test         # the site assets suite
uv run manage.py format            # ruff and prettier
uv run manage.py migrate           # create the tables the code declares and leave the rest alone
uv run manage.py seed --yes        # rebuild a local database and fill it
```

Run `uv run manage.py` with no command to see every one of them, and `uv run manage.py help <command>`
for the options of one. `APP_ENV=prod uv run manage.py migrate` runs a command against another
configuration.

A command of your own is one file in `commands/`, and the file name is the command, with a hyphen where
the module has an underscore. This is `commands/recreate_schema.py`, which answers `recreate-schema`:

```python
from helpers.database.database_helper import DatabaseHelper
from helpers.database.schema_helper import SchemaHelper
from helpers.management.base_command import BaseCommand
from helpers.management.command_error import CommandError
from helpers.settings import settings


class Command(BaseCommand):
    help = "Drop every table and build them again, losing all data."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="confirm that the data of this database may be lost")

    async def handle(self, yes: bool, **options):
        # Recreating drops data, so it never happens as a side effect of typing the command.
        if not yes:
            raise CommandError(f"this would drop every table of {settings.environment} at {DatabaseHelper.visible_database()}, so run it again with --yes once you are sure")

        await SchemaHelper.recreate_schema()
        self.stdout.write(f"schema recreated at {DatabaseHelper.visible_database()}", self.style.SUCCESS)
```

A `handle` may be a coroutine, `CommandError` refuses with an exit code, `call_command` runs one from
code, and every command answers `--verbosity`, `--traceback`, `--no-color` and `--force-color`.

## 🐳 Docker

One image, one compose file, and `APP_ENV` picks the configuration:

```bash
uv run manage.py docker-build
APP_ENV=prod uv run manage.py docker-start
```

The container applies the schema before it serves, so a table the image expects is never missing on
the first read.

> **Fill in the secrets of `config/prod.py` before the first start.** The process refuses to serve
> while `security.secret_key` or `security.encryption_keys` still carries the placeholder this
> repository publishes, and it names the one it found. [Deploy](docs/deploy.md) lists everything an
> environment fills in.

## 🔑 Configuration

Every value an environment is lives in its own Python file under `config/`, and `APP_ENV` picks which
one loads. Nothing in `config/` reads an environment variable, because a variable lives on a machine
and is lost with it, while the file says what the environment *is*.

> **The files published here declare the shape of an environment and never the secret.** Every secret in
> `config/stage.py` and `config/prod.py` is a placeholder, and whoever deploys fills in their own —
> stage keeps only the throwaway credentials of the database the compose file starts. Two
> guards fail the suite if a real credential, or anything shaped like one, ever lands in a published
> file.

## 🔐 Optional authentication

Email-code and social sign-in are **disabled by default**, including their controls on the site and
admin. Password sign-in remains available. Enable only the methods your installation needs in its
private Python configuration.

| Method | What the user does | What is created |
| --- | --- | --- |
| Email code | Enters an email, receives a six-digit code and confirms it | A normal site account, only after confirmation, if that email has no account in the brand |
| Social sign-in | Authorizes one of the configured providers | A normal site account, or a session for an identity explicitly connected to an existing account |
| Admin | Uses an enabled method belonging to an existing operator | A session with the account's existing permissions |

An email-code request creates no account. A newly confirmed email account has no password, and its
other profile fields keep their empty or configured defaults. Codes expire, accept a limited number of
attempts and can be consumed only once. The mail worker must be running to deliver them.

The supported social providers are Google, Apple, Facebook, Instagram, GitHub, LinkedIn, Microsoft
and Discord. Instagram supports **professional accounts**, as offered by its official API.
Apple requires HTTPS and a signing key. Each enabled provider needs its own registered application
and an exact callback URL such as `https://example.com/account/social/google/callback`.

A provider reporting an email already used by an account does not silently connect the two.
Sign in with the existing method and connect the provider from the profile. A provider that supplies no
verified email creates a site account with a generated username and an empty email field.
The admin never creates an operator or promotes a user through these flows.

Start with [authentication configuration](docs/configuration.md#optional-authentication), then follow
the [email-code and social account guide](docs/accounts.md#optional-email-code-sign-in) for the API,
provider setup, account connections, security contracts and troubleshooting.

## 📸 Screenshots

<p align="center">
    <img src="extras/images/site-light.png" alt="The FastKit site in its light palette">
</p>

<p align="center">
    <img src="extras/images/site-dark.png" alt="The FastKit site in its dark palette">
</p>

The palette is written by the server, so a page never draws light and then turns while somebody is
reading it. Both sides come from one declaration, and a test measures the contrast of every pair a
page puts one on top of the other.

<p align="center">
    <img src="extras/images/screenshot.png" alt="The FastKit admin listing the plans of two tenants">
</p>

That grid is not a screen anybody wrote. The columns, the search box, the filters, the ordering and
the pagination all come from one resource definition, and adding a resource adds a definition and
nothing else.

## 📚 Documentation

- [Architecture](docs/architecture.md) — the layers, and what each one is not allowed to do
- [Configuration](docs/configuration.md) — environments, tenants and what each section of the settings holds
- [Accounts](docs/accounts.md) — password and email-code sign-in, social providers, account connections, roles, groups, access rules and sessions
- [Site](docs/site.md) — the public pages, the session, cookies, CSRF and SEO
- [Admin](docs/admin.md) — resources, fields, reports and the screens they drive
- [Subscriptions](docs/subscriptions.md) — plans, entitlements, benefits and the delivery engine
- [Commerce](docs/commerce.md) — products, purchases and balances
- [Gateways](docs/gateways.md) — RevenueCat, Stripe and how to add another
- [Captcha](docs/captcha.md) — the providers and where they are asked
- [Jobs](docs/jobs.md) — the scheduler and what runs on it
- [Deploy](docs/deploy.md) — Docker, schema changes and what goes in which order

## ☕ Buy me a coffee

Support the continuous development of this project.

<a href='https://ko-fi.com/A0A412XEV' target='_blank'><img height='36' style='border:0px;height:36px;' src='https://storage.ko-fi.com/cdn/kofi2.png?v=6' border='0' alt='Buy Me a Coffee at ko-fi.com' /></a>

## 🖼️ Pictures

The `seed` command fills a local database with the pictures in `extras/seed/`, each drawn for the very thing it
illustrates, so the office gallery shows an office and a product shows a product. They live here on
purpose: seeding needs no network and draws the same thing every time.

Each one is stored through the very pipeline an operator's upload walks, at the exact resolution its
upload purpose declares — a banner at 1920×1080 cropped, an avatar at 256×256 cropped, a gallery photo
at 1600×900 cropped — so a seeded file is a real one. Change `settings.uploads` and the next seed
follows it. See [Configuration](docs/configuration.md#uploads).

## 📄 License

[MIT](https://opensource.org/licenses/MIT)

Copyright (c) 2026, Paulo Coutinho

---

Made with ❤️ by [Paulo Coutinho](https://github.com/paulocoutinhox)
