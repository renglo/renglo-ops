# AWS and Azure

`renglo` is one command. `CLOUD` picks the provider for the process. `aws` is the default. `azure` loads the Azure operator. Any other value raises `NotImplementedError`.

```bash
# This shell deploys with CDK.
export CLOUD=aws
renglo stack deploy --dry-run

# This shell deploys with Bicep.
export CLOUD=azure
renglo stack deploy --dry-run
```

`CLOUD` is an environment variable. It is not a field in `renglo.yaml`. The tenant file is shared. Only the operator below the choke reads AWS or Azure.

A tenant can also record which cloud it runs on, so a BOM deploy job can skip the other cloud. Omit `cloud` when the tenant is AWS. Set it only for Azure:

```yaml
# ops/acme-bom/renglo.yaml
name: acme1
cloud: azure
```

Leaving `cloud` out is the same as `cloud: aws`. `renglo state show` prints the key only when it is not `aws`.

---

## Command matrix

**Yes** means the command does that cloud's work. **No** means it raises `NotImplementedError` and names the cloud. **Same** means the command never calls a cloud SDK. It reads files, copies workflow templates, or calls the product HTTP API.

| Command | AWS | Azure | What it does |
| --- | --- | --- | --- |
| `renglo help` | Same | Same | Prints help. |
| `renglo doctor` | Yes | Yes | AWS checks CDK, the AWS CLI, CloudFormation, and SSM. Azure checks `az` and `bicep`. File, git, and BOM checks run on both. |
| `renglo status` | Yes | Yes | AWS reads CloudFormation. Azure reads the `renglo-<name>` deployment outputs. |
| `renglo state show` | Same | Same | Prints `renglo.yaml` as JSON after defaults. |
| `renglo state live` | Yes | No | AWS prints live stack state. Azure has no equivalent. |
| `renglo state local-config` | Yes | Yes | Writes the three local files. The keys inside them differ. See [Local files](#local-files). |
| `renglo init` | Yes | Yes | Writes `renglo.yaml` and `.renglo/local.yaml`. AWS requires a 12-digit account id. Azure requires a subscription GUID. |
| `renglo config init` | Yes | Yes | Same as `renglo init`. |
| `renglo config check` | Same | Same | Compares `github.repo` with the BOM checkout's `origin`. |
| `renglo auth init` | Same | Same | Writes `auth/providers.yaml`. It does not attach a provider. |
| `renglo auth apply` | No | Yes | Attaches Google or Okta on the Entra customer directory. On AWS, Cognito providers deploy with stack A. |
| `renglo stack deploy` | Yes | Yes | AWS runs CDK stacks. Azure deploys the hub only: resource group, storage, Cosmos, hub Function App, Foundry and models, workforce app, customer directory. Peers are not created here. |
| `renglo stack status` | Yes | Yes | Hub status for the selected cloud. |
| `renglo stack destroy` | Yes | Yes | AWS deletes the named CloudFormation stacks. Azure deletes the resource group `rg-<name>`. |
| `renglo account bootstrap` | Yes | Yes | AWS bootstraps the CDK toolkit. Azure registers resource providers (`Microsoft.Web`, `Microsoft.DocumentDB`, `Microsoft.Storage`, `Microsoft.CognitiveServices`, `Microsoft.Insights`). |
| `renglo peer deploy` | Yes | Yes | AWS deploys Lambda and/or ECS. Azure deploys a Function App per BOM peer. `compute: fargate` or `compute: ec2` raises on Azure. |
| `renglo peer list` | Same | Same | Lists peers from `placement.peers`. |
| `renglo peer show PEER` | Same | Same | Prints one peer from `placement.peers`. |
| `renglo peer status` | Yes | Yes | AWS reads the peer stack. Azure reports each peer as a Function App. |
| `renglo peer destroy` | Yes | Yes | AWS deletes the peer stack. Azure deletes that Function App. |
| `renglo release hub` | No | Yes | Azure builds wheels, lays out `.python_packages`, and publishes the hub Function App. On AWS the BOM workflow releases the hub. |
| `renglo release console` | No | Yes | Azure builds the Vite app and uploads it to the Static Web App. On AWS the BOM workflow releases the console. |
| `renglo release peer` | No | Yes | Azure zips the peer, sets app settings, and writes `bootstrap/peer-routes/<id>.json`. On AWS the BOM workflow releases peers. |
| `renglo developer grant PRINCIPAL` | No | Yes | Azure assigns Reader, Cosmos data, Blob, and Cognitive Services User. On AWS, use the installer role. |
| `renglo extension tree` | Same | Same | Prints the extension tree from the tenant file. |
| `renglo extension show HANDLE` | Same | Same | Prints one extension from the tenant file. |
| `renglo extension workflows check` | Same | Same | Compares each extension repo with the bundled publish workflow. |
| `renglo extension workflows sync` | Same | Same | Copies that workflow. The file uploads to CodeArtifact, and to Azure Artifacts when `PUBLISHER_FEEDS` is set. |
| `renglo wl check` | Same | Same | Compares white-label repos with the bundled workflows. |
| `renglo wl sync` | Same | Same | Copies those workflows, including the extra-feed upload step. |
| `renglo email sender-status` | Yes | No | SES. Azure invite mail is not implemented. |
| `renglo email verify-sender` | Yes | No | SES. |
| `renglo email allow ADDRESS` | Yes | No | SES. |
| `renglo email allow-status` | Yes | No | SES. |
| `renglo webhook status` | Yes | No | AWS webhook staging. |
| `renglo webhook stage PORTFOLIO` | Yes | No | AWS. |
| `renglo webhook unstage PORTFOLIO` | Yes | No | AWS. |
| `renglo admin create EMAIL` | Yes | No | Cognito admin user. |
| `renglo admin show EMAIL` | Yes | No | Cognito admin user. |
| `renglo user invite EMAIL` | Yes | Partial | With both `--token` and `--api-url`, the call is HTTP and works on either cloud. Without those two flags, AWS uses Cognito and Azure raises. |
| `renglo bom workflows check` | Same | Same | Compares the BOM repo with the bundled deploy workflows. |
| `renglo bom workflows sync` | Same | Same | Copies those workflows. They deploy AWS tenants. A tenant with `cloud: azure` is skipped by the matrix. |
| `renglo registry deploy` | Yes | Yes | AWS creates the CodeArtifact publisher stack. Azure creates the Azure Artifacts feeds listed for this publisher. |
| `renglo registry show` | Yes | Yes | AWS prints publisher stack outputs. Azure prints the pip and npm feed URLs. |
| `renglo registry check PKG VER` | Yes | No | AWS asks CodeArtifact whether that version exists. |
| `renglo publish` | Same | Same | Builds the package in `--path` and uploads it with twine from this machine. It does not fan out to every feed. The tag workflow does that. |

Examples:

```bash
# AWS hub. Peers are a second command.
export CLOUD=aws
renglo stack deploy --stack a,b
renglo peer deploy --peer-id handlers

# Azure hub, then one peer Function App. The hub deployment does not create peers.
export CLOUD=azure
renglo stack deploy
renglo peer deploy --peer-id handlers

# This peer is ECS-class. AWS deploys it. Azure refuses it.
# placement.peers.batch.compute is fargate
CLOUD=aws   renglo peer deploy --peer-id batch
CLOUD=azure renglo peer deploy --peer-id batch
# NotImplementedError: Azure peers are HTTP dispatch only.
```

```bash
# Application code. AWS refuses these three and tells you to use the BOM workflow.
export CLOUD=aws
renglo release hub          # NotImplementedError

export CLOUD=azure
renglo release hub
renglo release console
renglo release peer --peer-id handlers
```

```bash
# Invite. The HTTP form does not care which cloud the tenant runs on.
renglo user invite ada@acme.com --team ops --portfolio main \
  --api-url https://acme1.example.com --token "$RENGLO_TOKEN"
```

---

## Where configuration goes

Five places. Two are committed. One stays on the laptop. One is the process environment. One is generated after a deploy and is not the source of truth.

| Place | Committed? | Selects |
| --- | --- | --- |
| `CLOUD` | No. Shell or CI env | Which operator this process loads. Default `aws` |
| `<bom>/renglo.yaml` | Yes | The environment: name, account or subscription, packages, peers |
| `<workspace>/.renglo/local.yaml` | No | Which BOM this machine operates, and the AWS profile |
| `registry.yaml` | Yes, in the publisher repo | Feeds this publisher owns. One file can list AWS and Azure |
| GitHub Actions variables | In the package repo settings | How a tag logs in and which extra feeds receive the same artifact |
| `env_config.py`, `run.sh`, `.env.development` | No | What a developer laptop reads after `renglo state local-config --apply` |

### `CLOUD`

Set it in the shell that runs `renglo`, or in the ultrahost peer that runs the same verbs. The tenant file does not select the operator.

```bash
# Laptop, Azure
export CLOUD=azure
az login
renglo doctor
renglo stack deploy

# Ultrahost peer on Azure. No az login. The peer's managed identity is the credential.
export CLOUD=azure
```

`renglo doctor` with `CLOUD=azure` checks that `az` and `bicep` are on `PATH`. With `CLOUD` unset or `CLOUD=aws`, it checks the CDK libraries, the `cdk` CLI, and the `aws` CLI.

### `renglo.yaml`

One file per environment, at the root of the BOM checkout. The same keys exist for both clouds. The values change.

AWS:

```yaml
name: acme1
github:
  repo: acmeco/acme-bom
email:
  from: noreply@acme.com
  identity: email
platform: 0.1.0
accounts:
  staging:
    id: '123456789012'
    region: us-east-1
    enabled: true
  production:
    id: ''
    region: us-east-1
    enabled: false
registries:
  - domain: renglo
    python: python-store
    npm: npm-store
    account: '339713094352'
    scopes:
      - '@renglo'
placement:
  hub:
    - data
  peers:
    handlers:
      task_size: small
      compute: lambda_only
packages:
  data:
    python: renglo-data
    npm: '@renglo/data'
release:
  bom: 0.1.0
  console: 0.1.0
```

Azure. `accounts.staging.id` is the subscription GUID. `region` is an Azure location. `cloud: azure` tells the BOM matrix to skip this tenant, because those workflows still deploy AWS. `registries[].cloud` names the feed a later Azure install would pull. Peers that are Function Apps use `compute: lambda_only`. `fargate` and `ec2` have no Azure compute.

```yaml
name: acme1
cloud: azure
github:
  repo: acmeco/acme-bom
email:
  from: noreply@acme.com
  identity: email
platform: 0.1.0
accounts:
  staging:
    id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    region: eastus
    enabled: true
  production:
    id: ''
    region: eastus
    enabled: false
registries:
  - domain: renglo
    python: python-store
    npm: npm-store
    cloud: azure
placement:
  hub:
    - data
  peers:
    handlers:
      task_size: small
      compute: lambda_only
packages:
  data:
    python: renglo-data
    npm: '@renglo/data'
release:
  bom: 0.1.0
  console: 0.1.0
```

`renglo init` writes the file and checks the account shape for the current `CLOUD`.

```bash
# AWS. A non-digit account is rejected.
export CLOUD=aws
renglo init --no-input \
  --name acme1 \
  --github-repo acmeco/acme-bom \
  --email-from noreply@acme.com \
  --account 123456789012 \
  --region us-east-1

# Azure. A 12-digit account is rejected. A GUID is accepted.
export CLOUD=azure
renglo init --no-input \
  --name acme1 \
  --github-repo acmeco/acme-bom \
  --email-from noreply@acme.com \
  --account aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee \
  --region eastus
```

After `init` on Azure, add `cloud: azure` yourself. `init` does not write that key. The BOM deploy matrix reads it and skips the tenant until an Azure deploy workflow exists.

### `.renglo/local.yaml`

One per machine, gitignored, at the workspace root. It points at the BOM checkout.

```yaml
# <workspace>/.renglo/local.yaml
tenant: ops/acme-bom
profile: acme-staging
region: us-east-1
registry: /absolute/path/to/registry.yaml
```

| Field | AWS | Azure |
| --- | --- | --- |
| `tenant` | Path from the workspace root to the BOM directory | Same |
| `profile` | Named AWS CLI profile. `default` is refused for deploy | Unused. The laptop uses `az login`. Ultrahost uses the managed identity |
| `region` | AWS region when `AWS_REGION` is unset. Example `us-east-1` | Azure location when the command's `--region` is empty. Example `eastus` |
| `registry` | Absolute path to `registry.yaml` so `renglo registry` can omit `--registry` | Same path. `CLOUD` decides whether deploy creates CodeArtifact or Azure Artifacts |

Profile order on AWS is `--profile`, then `AWS_PROFILE`, then `profile` in this file.

```bash
# AWS deploy uses the named profile in local.yaml.
export CLOUD=aws
renglo stack deploy --stack a

# A registry in another account overrides the profile for that one command.
export CLOUD=aws
renglo registry deploy --profile publisher-admin --registry /abs/path/registry.yaml
```

### `registry.yaml`

Committed in the publisher's repository, not in the BOM. One publisher name can own a CodeArtifact domain and an Azure Artifacts feed. `renglo registry deploy` creates the feed for the `CLOUD` you are running. It does not create both in one invocation.

AWS only. This is what existing publishers already have. `feeds` is absent, so the publisher is one CodeArtifact domain.

```yaml
name: renglo
github_org: renglo
publish_repos:
  - renglo-lib
  - data
reader_accounts:
  - '123456789012'
python: python-store
npm: npm-store
```

```bash
export CLOUD=aws
renglo registry deploy --registry /abs/path/registry.yaml --profile publisher-admin
```

Both feeds. `feeds` replaces the implicit AWS-only list. Each entry has a `cloud`.

```yaml
name: renglo
github_org: renglo
publish_repos:
  - renglo-lib
  - data
reader_accounts:
  - '123456789012'
python: python-store
npm: npm-store
feeds:
  - cloud: aws
    domain: renglo
    python_repository: python-store
    npm_repository: npm-store
  - cloud: azure
    organization: contoso
    project: renglo
    feed: python-store
    npm_feed: npm-store
```

```bash
# Creates the CodeArtifact domain. Does not create the Azure feed.
export CLOUD=aws
renglo registry deploy --registry /abs/path/registry.yaml --profile publisher-admin

# Creates the Azure Artifacts feeds in that organization. Does not touch CodeArtifact.
export CLOUD=azure
az login
renglo registry deploy --registry /abs/path/registry.yaml

# Prints the Azure index URLs. Requires the azure feed entry above.
export CLOUD=azure
renglo registry show --registry /abs/path/registry.yaml
```

`renglo registry check` works on AWS. On Azure it raises `NotImplementedError`.

### Local files

`renglo state local-config` fills three files from the live deployment. They are generated. Edit `renglo.yaml`, redeploy, and run the command again.

```bash
# Preview only, under <workspace>/.renglo/local-dev/
renglo state local-config --dry-run

# Write them into the API tree and the console tree.
renglo state local-config --apply
```

`--apply` writes:

| File | Path |
| --- | --- |
| `env_config.py` | `<workspace>/dev/renglo-api/env_config.py` |
| `run.sh` | `<workspace>/dev/renglo-api/run.sh` |
| `.env.development` | `<workspace>/console/.env.development` |

AWS keys include `COGNITO_*` and `DYNAMODB_*`. Azure keys include `CLOUD`, `ENTRA_*`, `AZURE_COSMOS_*`, and `AZURE_AI_*`.

Azure `env_config.py` looks like this after a deploy that returned those outputs:

```python
WL_NAME = 'acme1'
CLOUD = 'azure'

FILES_BUCKET = 'data'
AZURE_STORAGE_ACCOUNT = 'acme1storage'

ENTRA_TENANT_ID = '11111111-2222-3333-4444-555555555555'
ENTRA_CLIENT_ID = ''
ENTRA_CLIENT_SECRET = ''
ENTRA_TENANT_DOMAIN = 'acme1.onmicrosoft.com'

AZURE_COSMOS_DATABASE_NAME = 'renglo'
AZURE_COSMOS_ACCOUNT_ENDPOINT = 'https://acme1.documents.azure.com:443/'
AZURE_CLIENT_ID = ''

AZURE_AI_ENDPOINT = 'https://acme1.cognitiveservices.azure.com/'
AZURE_AI_MODELS = 'gpt-4o'
AZURE_AI_LOCATION = 'eastus'
```

Azure `run.sh`:

```sh
#!/bin/sh
export CLOUD=azure
export AZURE_AI_LOCATION=eastus
exec "$@"
```

Azure `console/.env.development`:

```text
VITE_API_URL='http://127.0.0.1:5001'
VITE_WEBSOCKET_URL=''
VITE_CLOUD=azure

VITE_COGNITO_REGION=''
VITE_COGNITO_USERPOOL_ID=''
VITE_COGNITO_APP_CLIENT_ID=''

VITE_ENTRA_TENANT_ID=11111111-2222-3333-4444-555555555555
VITE_ENTRA_CLIENT_ID=

VITE_DEV_MODE=true
VITE_WL_PACKAGE='@acme/wl'
```

Customer-directory client secrets, written by the Azure hub deploy, go to `RENGLO_CUSTOMER_SECRETS` or, if that is unset, `./.renglo/customer-secrets`. That file stays on the machine that ran the deploy.

### What you set before the first deploy

AWS:

```bash
export CLOUD=aws
export AWS_PROFILE=acme-staging
# .renglo/local.yaml has profile: acme-staging and region: us-east-1
# renglo.yaml accounts.staging.id is 12 digits, region us-east-1
renglo doctor
renglo account bootstrap
renglo stack deploy --stack a,b
```

Azure:

```bash
export CLOUD=azure
az login
# .renglo/local.yaml region is eastus, or you pass --region eastus
# renglo.yaml accounts.staging.id is the subscription GUID
# renglo.yaml has cloud: azure
renglo doctor
renglo account bootstrap
renglo stack deploy
renglo peer deploy --peer-id handlers
renglo release hub
renglo release console
renglo release peer --peer-id handlers
renglo state local-config --apply
```

---

## Publishing one package to AWS and Azure

Publish and deploy are different jobs.

A **tag** builds one wheel or one npm pack. That artifact is cloud-neutral. The workflow uploads those same bytes to every feed the publisher lists. A bugfix in `renglo-lib` lands in CodeArtifact and in Azure Artifacts from one tag.

A **tenant deploy** pulls from one feed, the feed for that tenant's cloud. An AWS tenant installs from CodeArtifact. An Azure tenant will install from Azure Artifacts. A library tag does not push code onto every installation.

Until a tenant row is deployed by an Azure workflow, an Azure installation gets application code from `renglo release hub`, `renglo release console`, and `renglo release peer`, not from the BOM deploy YAML. Those commands build from the workspace, the way the Azure scripts did.

### 1. Give the publisher both feeds

Edit `registry.yaml` as in the [registry section](#registryyaml). Deploy each side once:

```bash
export CLOUD=aws
renglo registry deploy --registry /abs/path/registry.yaml --profile publisher-admin

export CLOUD=azure
az login
renglo registry deploy --registry /abs/path/registry.yaml
```

Add the GitHub repository's short name to `publish_repos` before the first tag, then redeploy the AWS publisher so the publish role trusts that repo:

```yaml
publish_repos:
  - renglo-lib
  - data
```

### 2. Point the package repository at those feeds

The package repo is `renglo-lib`, an extension, or a white-label pack. Copy the bundled workflow if it is not there yet:

```bash
# Extension repos
renglo extension workflows sync

# White-label packs
renglo wl sync
```

That copies one workflow file. It still uploads to CodeArtifact. An extra step uploads to every Azure feed in `PUBLISHER_FEEDS`. An empty variable skips that step, so AWS-only repos keep working.

Set these GitHub Actions repository variables on the package repo:

| Variable | Example | Required |
| --- | --- | --- |
| `AWS_PUBLISH_ROLE_ARN` | `arn:aws:iam::339713094352:role/RengloPublish` | Yes, for CodeArtifact |
| `PUBLISHER_NAME` | `renglo` | Yes. SSM `/publisher/renglo/config` |
| `AWS_REGION` | `us-east-1` | Yes |
| `PUBLISHER_FEEDS` | JSON below | Only when this package should also land in Azure Artifacts |

`PUBLISHER_FEEDS` for a publisher that owns both:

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
    "organization": "contoso",
    "project": "renglo",
    "feed": "python-store",
    "npm_feed": "npm-store"
  }
]
```

The workflow's CodeArtifact upload always runs. The extra step skips every `cloud: aws` entry, because that upload already happened, and uploads the same files to each `cloud: azure` entry. A feed with any other `cloud` fails the job.

There is no `publish-extension-azure.yml`. Do not add a workflow that runs `func azure functionapp publish` from the package repo. Writing a Function App is `renglo release`, run from the CLI or from ultrahost, for one tenant.

### 3. Tag

```bash
cd renglo-lib
git tag v0.1.16
git push origin v0.1.16
```

The workflow builds `package/dist/*.whl` once. Twine uploads that wheel to CodeArtifact, then to `https://pkgs.dev.azure.com/contoso/renglo/_packaging/python-store/pypi/upload/` when the Azure feed is in `PUBLISHER_FEEDS`. An extension that also has `ui/package.json` does the same for npm: CodeArtifact first, then `https://pkgs.dev.azure.com/contoso/renglo/_packaging/npm-store/npm/registry/`.

### 4. Install on one tenant

The AWS tenant's `renglo.yaml` lists the CodeArtifact domain. The BOM workflow logs into that domain and deploys the pin. It does not look at the Azure feed.

```yaml
# AWS tenant. cloud is omitted.
registries:
  - domain: renglo
    python: python-store
    npm: npm-store
    account: '339713094352'
```

```bash
# In the BOM repo, after the tag exists in CodeArtifact.
renglo bom workflows sync
```

The Azure tenant records `cloud: azure`. The current BOM workflow skips it. Install that tenant from the operator until an Azure deploy workflow exists:

```bash
export CLOUD=azure
az login
renglo release hub
renglo release console
renglo release peer --peer-id handlers
```

`renglo publish --path .` on a laptop uploads whatever twine is logged into on that machine. It does not read `PUBLISHER_FEEDS`. Use the tag workflow when the artifact has to reach every feed.
