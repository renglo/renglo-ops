// Flex Consumption Function App, matching the example1102 app:
// Linux, Python 3.12, 2048 MB instances, user-assigned identity,
// a host storage account with shared keys disabled, Log Analytics,
// and Application Insights. The same identity reads and writes Cosmos.

@description('Region of the environment resource group.')
param location string

@description('Environment name, applied as a tag and used in resource names.')
param envName string

@description('Globally unique host storage account name. 3-24 lowercase letters and digits.')
@maxLength(24)
param hostStorageAccountName string

@description('Globally unique Function App name.')
@minLength(2)
@maxLength(60)
param functionAppName string

@description('Cosmos account in this resource group. The function identity is granted data-plane access.')
param cosmosAccountName string

@description('Cosmos SQL endpoint, stored as COSMOS_ACCOUNT_ENDPOINT.')
param cosmosEndpoint string

@description('Cosmos SQL database name, stored as COSMOS_DATABASE_NAME.')
param cosmosDatabaseName string

@description('Object id of the account that runs the app locally. deploy.sh sets this to the signed-in user so that account can read and write Cosmos. Empty grants only the Function App identity.')
param localPrincipalId string = ''

@description('Foundry endpoint stored as AZURE_AI_ENDPOINT. Empty leaves the LLM settings unset.')
param aiEndpoint string = ''

@description('Deployment names stored as AZURE_AI_MODELS. This is the model whitelist.')
param aiModels string = ''

@description('Region stored as AZURE_AI_LOCATION.')
param aiLocation string = ''

@description('Memory per instance, in MB. example1102 uses 2048.')
@allowed([
  512
  2048
  4096
])
param instanceMemoryMB int = 2048

@description('Maximum instances. example1102 uses 100.')
@minValue(40)
@maxValue(1000)
param maximumInstanceCount int = 100

var deploymentContainerName = 'app-package'
var storageRoleIds = [
  'b7e6dc6d-f1e8-4753-8033-0f276bb0955b' // Storage Blob Data Owner
  'ba92f5b4-2d11-453d-a403-e96b0029c9fe' // Storage Blob Data Contributor
  '974c5e8b-45b9-4653-ba55-5f855dd0fb88' // Storage Queue Data Contributor
  '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3' // Storage Table Data Contributor
]
var cosmosDataContributorRoleId = '00000000-0000-0000-0000-000000000002'
var aiSettings = empty(aiEndpoint) ? {} : {
  AZURE_AI_ENDPOINT: aiEndpoint
  AZURE_AI_MODELS: aiModels
  AZURE_AI_LOCATION: aiLocation
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-${envName}'
  location: location
  tags: {
    env: envName
  }
}

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${envName}'
  location: location
  tags: {
    env: envName
  }
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
  }
}

resource applicationInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${envName}'
  location: location
  kind: 'web'
  tags: {
    env: envName
  }
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: workspace.id
  }
}

resource hostStorage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: hostStorageAccountName
  location: location
  tags: {
    env: envName
  }
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    defaultToOAuthAuthentication: true
    supportsHttpsTrafficOnly: true
    minimumTlsVersion: 'TLS1_2'
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: hostStorage
  name: 'default'
}

resource deploymentContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: deploymentContainerName
  properties: {
    publicAccess: 'None'
  }
}

resource storageRoles 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for roleId in storageRoleIds: {
  name: guid(hostStorage.id, identity.id, roleId)
  scope: hostStorage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleId)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}]

resource plan 'Microsoft.Web/serverfarms@2024-04-01' = {
  name: 'flex-${envName}'
  location: location
  kind: 'functionapp'
  tags: {
    env: envName
  }
  sku: {
    name: 'FC1'
    tier: 'FlexConsumption'
  }
  properties: {
    reserved: true
  }
}

resource functionApp 'Microsoft.Web/sites@2024-04-01' = {
  name: functionAppName
  location: location
  kind: 'functionapp,linux'
  tags: {
    env: envName
  }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${hostStorage.properties.primaryEndpoints.blob}${deploymentContainerName}'
          authentication: {
            type: 'UserAssignedIdentity'
            userAssignedIdentityResourceId: identity.id
          }
        }
      }
      scaleAndConcurrency: {
        maximumInstanceCount: maximumInstanceCount
        instanceMemoryMB: instanceMemoryMB
      }
      runtime: {
        name: 'python'
        version: '3.12'
      }
    }
    siteConfig: {
      minTlsVersion: '1.2'
      // The Functions host answers browser preflight before Flask runs.
      // These match renglo_api.cors_origins.DEV_ORIGINS, plus the Azure portal.
      // deploy.sh adds the hosted Static Web App after this list is written.
      // Flask still has to allow that same origin through FE_BASE_URL.
      cors: {
        allowedOrigins: [
          'http://127.0.0.1:5173'
          'http://127.0.0.1:5174'
          'http://127.0.0.1:3000'
          'http://localhost:3000'
          'https://portal.azure.com'
        ]
        supportCredentials: false
      }
    }
  }
  dependsOn: [
    deploymentContainer
    storageRoles
    applicationInsights
  ]
}

resource appSettings 'Microsoft.Web/sites/config@2024-04-01' = {
  parent: functionApp
  name: 'appsettings'
  properties: union({
    AzureWebJobsStorage__blobServiceUri: 'https://${hostStorage.name}.blob.${environment().suffixes.storage}'
    AzureWebJobsStorage__queueServiceUri: 'https://${hostStorage.name}.queue.${environment().suffixes.storage}'
    AzureWebJobsStorage__tableServiceUri: 'https://${hostStorage.name}.table.${environment().suffixes.storage}'
    AzureWebJobsStorage__credential: 'managedidentity'
    AzureWebJobsStorage__clientId: identity.properties.clientId
    APPLICATIONINSIGHTS_CONNECTION_STRING: applicationInsights.properties.ConnectionString
    AZURE_CLIENT_ID: identity.properties.clientId
    ENV_NAME: envName
    CLOUD: 'azure'
    COSMOS_DATABASE_NAME: cosmosDatabaseName
    COSMOS_ACCOUNT_ENDPOINT: cosmosEndpoint
  }, aiSettings)
}

resource cosmosAccount 'Microsoft.DocumentDB/databaseAccounts@2025-10-15' existing = {
  name: cosmosAccountName
}

// Cosmos checks principalId in Microsoft Entra ID. An identity created in this
// same deployment is sometimes not visible yet, and this assignment fails with
// "principal ID was not found". deploy.sh retries once after that error.
resource cosmosDataContributor 'Microsoft.DocumentDB/databaseAccounts/sqlRoleAssignments@2025-10-15' = {
  parent: cosmosAccount
  name: guid(cosmosAccount.id, identity.id, cosmosDataContributorRoleId)
  properties: {
    roleDefinitionId: '${cosmosAccount.id}/sqlRoleDefinitions/${cosmosDataContributorRoleId}'
    principalId: identity.properties.principalId
    scope: cosmosAccount.id
  }
}

// The signed-in account already exists in Microsoft Entra ID, so this
// assignment does not wait on identity replication.
resource localCosmosDataContributor 'Microsoft.DocumentDB/databaseAccounts/sqlRoleAssignments@2025-10-15' = if (!empty(localPrincipalId)) {
  parent: cosmosAccount
  name: guid(cosmosAccount.id, localPrincipalId, cosmosDataContributorRoleId)
  properties: {
    roleDefinitionId: '${cosmosAccount.id}/sqlRoleDefinitions/${cosmosDataContributorRoleId}'
    principalId: localPrincipalId
    scope: cosmosAccount.id
  }
}

output functionAppName string = functionApp.name
output functionAppHostName string = functionApp.properties.defaultHostName
output hostStorageAccountName string = hostStorage.name
output identityClientId string = identity.properties.clientId
