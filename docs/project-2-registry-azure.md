# Project 2 — Registry on Azure

Goal: the private packages this environment runs can be installed **by version** from an Azure Artifacts feed, instead of cloned from a git repository at a pinned commit.

Prerequisite: [configuration.md](configuration.md). The AWS counterpart is [project-2-registry.md](project-2-registry.md). One `registry.yaml` can host both. `CLOUD` decides which side a deploy creates.

Skip this project when every package the environment installs comes from public PyPI and npmjs.

---

## Why a registry

Cloning a private repository is how code gets written. It is a poor way to distribute code, and it stops working as soon as any of this is true:

- The CI token of the consuming environment cannot read that repository's history.
- Several orgs each ship extensions from their own GitHub organisation.
- You want semver and rollback (for example `mail==1.4.0`) instead of a commit SHA nobody can read.
- The people writing an extension should not have to hard-code who runs it, or in which Azure subscription.

A registry puts a versioned artifact between the repository and the environment. Python and npm packages both land in one Azure Artifacts feed. An extension produces both artifacts, and both go to that feed.

| Artifact | Where it lands | Example name |
| --- | --- | --- |
| Python package — handlers, APIs, blueprints inside the wheel | Azure Artifacts feed, PyPI protocol | `renglo-data` |
| UI package — console screens and widgets | The same feed, npm protocol | `@renglo/data` |

Platform libraries use the same path. The path is always the same: tag, package, registry.

```text
  GitHub: renglo/data
       │  git tag v1.4.0
       ▼
  The Azure DevOps organization that owns the packages
  Feed "python-store" in organization "renglo"
       │  pip install renglo-data==1.4.0
       ▼
  Any identity granted Feed Reader on that feed
```

---

## The registry, and who touches it

A registry is a warehouse with a fixed address. It does not change much once built.

Three things happen around packages and registries, and they belong to different people on different clocks.

| # | Process | Persona | How often |
| --- | --- | --- | --- |
| 1 | **Build the registry** — create the Azure DevOps organization, deploy the feed, edit `registry.yaml` | Operator | Once per registry, then rarely |
| 2 | **Give a repository a slot** — let one GitHub repo publish into the feed | Operator and developer, together | Once per repository |
| 3 | **Put packages on the registry** — publish a version | Developer, through CI | Constantly |

A fourth thing is the point of the warehouse: an environment **reading** a package by version. That is [at the end of this doc](#reading-from-a-registry).

The host is an **Azure DevOps organization**, billed to an Azure subscription. It is not a resource group, and `renglo stack deploy` does not create it. The organization URL is `https://dev.azure.com/<organization>`. The feed lives at `https://pkgs.dev.azure.com/<organization>/_packaging/<feed>/`.

Several publishers can share one organization. Each publisher is its own feed, and feed names in one organization must be unique, so a second publisher cannot also be named `python-store`. The other shape is one organization per publisher, with every organization billed to the same subscription. A customer's subscription does not host the feed. It is a reader.

`renglo registry deploy` creates the feed named in `registry.yaml`. It does not create the Azure DevOps organization. Microsoft requires that organization to be created in the browser. There is no CLI or REST API for it.

### What Azure trusts

`publish_repos` is the AWS gate. On AWS it becomes the OIDC trust policy of `GitHubActionsPublishRole-<name>`. The Azure deploy does not read it. Azure Artifacts does not accept a push because the caller is `github.com/<org>/<repo>`.

A push is accepted when the caller presents a credential that has the **Feed Publisher (Contributor)** role on that feed. A download is accepted when the caller has **Feed Reader**. Those identities live in the Entra tenant the DevOps organization is connected to. A subscription GUID has no permission on the feed.

`reader_accounts` is the AWS allowlist of account ids. The Azure deploy does not apply it. Grant readers on the feed itself, as described in [Reading from a registry](#reading-from-a-registry).

---

## Process 1 — the operator builds the registry

Use the Azure subscription that will **pay for** the organization. A Renglo environment does not have to be running in that subscription. The signed-in user has to be allowed to create feeds in the organization.

### Create the Azure DevOps organization

Sign in to the browser as the same account `az login` uses. Confirm it with:

```bash
az account show --query "{name:name, user:user.name, subscription:id}" -o json
```

Open [https://aex.dev.azure.com/me](https://aex.dev.azure.com/me). If that page asks you to create an Azure account, the browser is signed in as someone else. Switch to the account from `az account show`. Do not create a second subscription.

If the account has no organization yet, choose **New organization**:

1. Enter the organization name. Use letters, digits, and hyphens. Start with a letter or digit, end with a letter or digit, and stay under 50 characters. This name is the `<organization>` in every URL below.
2. Choose a hosting geography. It stays with the organization.
3. Select the Azure subscription from `az account show` for billing. A new organization includes the free tier (the first five Basic users, and 2 GiB of Artifacts). Usage past that is billed to this subscription.

The organization is then `https://dev.azure.com/<organization>`.

### Create the registry repository

Start from the public template [renglo/example-registry](https://github.com/renglo/example-registry). On GitHub, click **Use this template**, and name the copy something like `<org>-registry` (for example `renglo-registry`). That repository holds `registry.yaml` and nothing else. No environment BOM, no application code.

`name` in the file is the publisher's short name. It is the CodeArtifact domain when this same file is deployed with `CLOUD=aws`. It is not the Azure DevOps organization name, and it is not the feed name. Keep it short (`renglo`, `apollo`).

### `registry.yaml`

Fill this in before the first deploy. Later changes take effect when you redeploy.

A publisher that also has a CodeArtifact domain keeps the top-level keys and lists both clouds. `feeds` is the list `CLOUD=azure` reads. With `CLOUD=aws`, deploy still builds the CodeArtifact stack from `name`, `python`, `npm`, `publish_repos`, and `reader_accounts`.

```yaml
name: renglo
github_org: renglo
publish_repos:
  - renglo-lib
  - data
reader_accounts: []
python: python-store
npm: npm-store
feeds:
  - cloud: aws
    domain: renglo
    python_repository: python-store
    npm_repository: npm-store
  - cloud: azure
    organization: renglo
    feed: python-store
```

An Azure-only publisher still needs the `feeds` list. Without it, `renglo registry deploy` reports that no Azure feed is listed and does not call Azure.

```yaml
name: renglo
github_org: renglo
publish_repos:
  - renglo-lib
  - data
reader_accounts: []
python: python-store
npm: npm-store
feeds:
  - cloud: azure
    organization: renglo
    feed: python-store
```

| Field | What to set |
| --- | --- |
| `name` | Publisher short name. Used by the CodeArtifact stack. Azure Artifacts does not name the feed from this field. |
| `github_org` | GitHub org that owns the product repos. The Azure feed does not use it as a trust policy. |
| `publish_repos` | Repo short names allowed to assume the AWS publish role. `["*"]` trusts any repo in `github_org` on AWS. Azure ignores this list. |
| `reader_accounts` | AWS account ids allowed to install from the CodeArtifact domain. Azure ignores this list. Grant Feed Reader on the feed instead. |
| `python` / `npm` | CodeArtifact repository names. Leave them as `python-store` and `npm-store`. |
| `feeds[].cloud` | `azure` for the feed this document deploys. Include an `aws` entry when the same file also describes CodeArtifact. |
| `feeds[].organization` | Azure DevOps organization slug, the name you created above. Not the GitHub org, and not the subscription id. |
| `feeds[].feed` | Feed name. `python-store` when this organization belongs to one publisher. A second publisher in the same organization needs a different name. |
| `feeds[].project` | Leave it out. The feed is organization-scoped, and the URL has no project segment. Set it only when the feed must live inside an existing project. The project must already exist. |
| `feeds[].npm_feed` | Leave it out. Python and npm then share `feed`. Azure Artifacts stores both protocols in one feed. If you set `npm_feed` to a different name, the npm job publishes there, and `renglo registry deploy` does not create that second feed. |

### Install the Azure DevOps CLI and deploy

`az artifacts` comes from the Azure DevOps extension. Without it, `az artifacts` is not a command.

```bash
az extension add --name azure-devops
az login
export CLOUD=azure

cd ops/renglo-registry
renglo registry deploy --registry registry.yaml --dry-run
renglo registry deploy --registry registry.yaml
```

From anywhere else, pass the absolute path. `CLOUD` must be `azure` in this shell. Unset, the same command deploys the CodeArtifact stack.

`--dry-run` prints `az artifacts feed create` and does not call Azure. A real deploy runs that command for each `cloud: azure` entry. It creates one feed, named by `feed`.

Confirm the feed. The deploy prints the feed name even when `az` fails, so the printed dict is not proof:

```bash
az artifacts feed show \
  --name python-store \
  --organization https://dev.azure.com/renglo
```

A second deploy is safe. Creating a feed that already exists fails inside `az`, and the command still exits 0. `feed show` is the check.

Store the path so later commands can omit `--registry`:

```yaml
# .renglo/local.yaml
tenant: ops/acme-bom
region: eastus
registry: /absolute/path/to/registry.yaml
```

`profile` in that file is the AWS CLI profile. Azure uses `az login`.

### What the deploy created

| Resource | Name |
| --- | --- |
| Azure DevOps organization | The one you created in the browser. Deploy does not create it. |
| Feed | `feeds[].feed`, default `python-store` |
| Python index | `https://pkgs.dev.azure.com/<organization>/_packaging/<feed>/pypi/simple/` |
| npm registry | `https://pkgs.dev.azure.com/<organization>/_packaging/<feed>/npm/registry/` |
| Upload URL | `https://pkgs.dev.azure.com/<organization>/_packaging/<feed>/pypi/upload/` |

`renglo registry show` prints the Python and npm URLs from `registry.yaml`. It does not ask Azure whether the feed exists.

```bash
export CLOUD=azure
renglo registry show --registry registry.yaml
```

```text
python: https://pkgs.dev.azure.com/renglo/_packaging/python-store/pypi/simple/
npm: https://pkgs.dev.azure.com/renglo/_packaging/python-store/npm/registry/
```

The feed is empty until Process 3 runs. `renglo registry check` is AWS-only. On Azure it raises `NotImplementedError`.

The account that ran the deploy is an owner of the feed. The feed is private to the organization.

### The registry repo goes quiet now

After this deploy, the registry repository is mostly idle. It holds `registry.yaml` for when the organization, the feed name, or the AWS reader list changes.

Publishing a new package version does not use that repo. Developers tag the product repository. They never need a clone of the registry repo.

---

## Process 2 — giving a repository a slot

### Operator: the feed and the publisher credential

Azure does not learn the GitHub repository from `publish_repos`. Do this instead.

1. In the organization, open Artifacts, select the feed, and open Feed settings → Permissions.
2. Add the identity that will publish. Give it **Feed Publisher (Contributor)**. That role can push packages. Feed Owner can also delete the feed and change settings. Use Owner only for the operator.
3. Create a Personal Access Token for that identity, scoped to this organization, with **Packaging (Read & write)**. User settings → Personal access tokens. Treat the token as a secret. It is not limited to one GitHub repository.

Send the developer the feed list and the token. Every repo on this feed reuses the same list. The token is a secret of the publishing identity. Rotate it by creating a new token and revoking the old one.

`PUBLISHER_FEEDS` is the same list as `feeds` in `registry.yaml`:

```json
[
  {
    "cloud": "aws",
    "domain": "renglo",
    "python_repository": "python-store",
    "npm_repository": "npm-store"
  },
  {
    "cloud": "azure",
    "organization": "renglo",
    "feed": "python-store"
  }
]
```

Drop the `aws` object when this publisher has no CodeArtifact domain.

The bundled publish workflow uploads to CodeArtifact with `AWS_PUBLISH_ROLE_ARN`, then uploads the same files to each `cloud: azure` entry in `PUBLISHER_FEEDS`. That Azure step calls `twine` and `npm publish` with the feed URL and does not send a token. A tag fails at that step until the workflow is given the Packaging token: `TWINE_USERNAME` and `TWINE_PASSWORD` for Python, and an npm auth token for `pkgs.dev.azure.com`. `TWINE_USERNAME` can be any non-empty string. `TWINE_PASSWORD` is the Packaging token.

### Developer: set the variables

On the **product repo** → Settings → Secrets and variables → Actions.

| Name | Kind | Value |
| --- | --- | --- |
| `PUBLISHER_FEEDS` | Variable | The JSON above |
| `AWS_PUBLISH_ROLE_ARN` | Variable | Only when this repo also publishes to CodeArtifact. From `renglo registry show` with `CLOUD=aws`. |
| `PUBLISHER_NAME` | Variable | `name` from `registry.yaml`, for example `renglo`. The CodeArtifact job reads it. |
| `AWS_REGION` | Variable | Region of the CodeArtifact stack, for example `us-east-1`. |
| Packaging token | Secret | The operator's Packaging token, once the workflow is wired to read it. |

### Developer: sync the publish workflows

Canonical publish files ship inside `renglo-ops`. Copy them with the sync commands below, run from the product workspace (the directory that holds `.renglo/local.yaml`). Each command finds the matching checkouts, writes the bundled files, and leaves package names and versions in place. `--dry-run` prints the paths and does not write them. The matching `check` lists drift before you sync. After either sync, commit the listed files in that product repository so GitHub Actions sees them. Run the same commands again after a newer `renglo-ops`.

**Extensions.** `renglo extension workflows sync` looks under `extensions/` for a directory that has `package/pyproject.toml`, `ui/package.json`, or both. It writes `.github/workflows/publish-extension.yml` and removes a leftover `.github/workflows/publish.yml`.

```bash
renglo extension workflows check
renglo extension workflows sync --dry-run
renglo extension workflows sync
```

That workflow runs on pushed `v*` tags and on manual dispatch, and publishes whichever trees exist.

| Tree | Result |
| --- | --- |
| `package/pyproject.toml` | Python wheel to the Azure feed's PyPI upload URL, and to CodeArtifact when the AWS variables are set |
| `ui/package.json` | npm package to the same feed's npm registry, and to CodeArtifact when the AWS variables are set |

A missing tree skips that job. One tag can publish both. Repo-root `blueprints/*.json` are copied into the Python package before the build.

**White-label.** `renglo wl sync` looks under `dev/` and at the workspace root for a directory named `wl` or ending in `-wl`. It writes `.github/workflows/publish-python.yml`, `.github/workflows/publish-npm.yml`, and `wl_build.py`. When `[tool.renglo] platform` or `renglo.platform` is missing, it fills that pin from `platform` in `renglo.yaml`.

```bash
renglo wl check
renglo wl sync --dry-run
renglo wl sync
```

Those workflows also run on pushed `v*` tags and on manual dispatch. `publish-python.yml` builds the wheel, staging `locales/` and `assets/` through `wl_build.py`. `publish-npm.yml` publishes the npm package. Both have the same Azure upload step as the extension workflow.

### Optional: also publish to public PyPI or npmjs

Tags publish to the private feed unless you opt in. Set the repository variable `PUBLISH_PUBLIC=true` (or use the workflow dispatch checkbox) and add `PYPI_API_TOKEN` and `NPM_TOKEN` secrets on that repo. A public release is not something you take back. Publish a newer version instead. Leave it off for proprietary code.

---

## Process 3 — the developer releases a version

From here on this is a developer loop. The version installed comes from the manifest (`pyproject.toml`, `package.json`), not from the tag string. Keep them aligned.

1. On the branch with the code, bump `version` in `package/pyproject.toml` and, for an extension, `ui/package.json` to the same semver. Commit.
2. Merge into `main` and push.
3. Tag that commit and push the tag.

```bash
git checkout main
git pull origin main
git merge your-branch
git push origin main
git tag v1.0.1
git push origin v1.0.1
```

The tag starts the publish workflow. Confirm the run in the Actions tab, then confirm the version is in the feed before any environment pins it. Open `https://dev.azure.com/<organization>/_artifacts` and select the feed. `renglo registry check` does not query Azure Artifacts.

`renglo publish --path .` builds with `python -m build` and uploads with `twine` from this machine, to whatever index twine is already logged into. It does not read `PUBLISHER_FEEDS`. The tag on the product repo is the path CI takes.

To push one wheel by hand:

```bash
export TWINE_USERNAME=renglo
export TWINE_PASSWORD=<packaging-token>
twine upload \
  --repository-url https://pkgs.dev.azure.com/renglo/_packaging/python-store/pypi/upload/ \
  dist/*
```

---

## Reading from a registry

Everything above is the hosting side. An environment that only consumes packages does this and nothing else.

Add a row to `registries` in the BOM `renglo.yaml`. `cloud: azure` marks the row as an Azure Artifacts feed. `domain` is the publisher short name, the same value as `name` in that publisher's `registry.yaml`.

```yaml
registries:
  - domain: renglo
    python: python-store
    npm: npm-store
    cloud: azure
    scopes:
      - '@renglo'
```

`registries` and `registry.yaml` are two files because one feed serves many environments. `registries` is what this environment pulls from. `registry.yaml` is the shelf the publisher hosts.

Two things have to be true before an install succeeds:

1. The row exists here, so the install knows which feed to log in to.
2. The feed owner has granted this environment's identity **Feed Reader**.

Grant it in the feed's Permissions page, or with the feed permissions API. The identity has to be a user, group, or service principal in the Entra tenant connected to the publisher's DevOps organization.

- The reader's subscription is in that same tenant. Grant Feed Reader to the environment's managed identity, or to a group that contains it.
- The reader's subscription is in another tenant. A subscription id cannot be added. Create an app registration in the publisher's tenant, grant that app Feed Reader, and add a federated credential whose subject is the reader's managed identity. The reader's deploy exchanges its own identity for a token that can read the feed. A guest user in the publisher tenant, granted Feed Reader, is the other option. A Packaging token also downloads packages. It does not record which account is allowed, so it is a poor stand-in for the allowlist.

An Azure environment does not install from this row yet. `renglo release hub`, `renglo release console`, and `renglo release peer` build from the workspace checkout. The row is the record of which feed that environment is allowed to use when the Azure install path reads `registries`.

When that install exists, it is the same shape as the AWS login:

```bash
pip install "renglo-data==1.4.0" \
  --index-url https://pkgs.dev.azure.com/renglo/_packaging/python-store/pypi/simple/
```

The index request carries the Feed Reader credential. Moving to 1.5.0 is a bump of the pin, not a re-clone.

---

## Next

Decide where each of those packages runs: [project-3-extensions.md](project-3-extensions.md).
