// Subscription deployment so this file can create the resource group.
//
//   az deployment sub create \
//     --location eastus \
//     --template-file main.bicep \
//     --parameters main.bicepparam
//
// Container Apps and Web PubSub are additional modules scoped to the
// same resource group. ../cnsl/publish.sh creates the console Static Web App.
// The Foundry module is the chat service for CLOUD=azure. Its deployment
// name is the AZURE_AI_MODELS whitelist. The account can host any publisher.

targetScope = 'subscription'

@description('Environment name. Lowercase letters, numbers, and hyphens. Names the resource group, the Cosmos database, and the prefix of every resource.')
@minLength(2)
@maxLength(20)
param envName string

@description('Region for this environment. Chosen once and kept for the life of the resource group.')
param location string = 'eastus'

@description('Object id of the account that runs the app locally. deploy.sh sets this to the signed-in user.')
param localPrincipalId string = ''

@description('Name shown on the customer sign-in page. Empty uses envName. This is chosen when the customer directory is created.')
param customerDisplayName string = ''

@description('One Function App per peer from placement.peers. deploy.sh fills this. Empty deploys the hub only.')
param peers array = []

@description('Console redirect URIs. The local app serves the sign-in callback and the logout return on port 5174.')
param consoleRedirectUris array = [
  'http://127.0.0.1:5174/callback'
  'http://localhost:5174/callback'
  'http://127.0.0.1:5174/login'
  'http://localhost:5174/login'
]

var subscriptionSuffix = take(replace(subscription().subscriptionId, '-', ''), 8)
var europeRegions = [
  'northeurope'
  'westeurope'
  'uksouth'
  'ukwest'
  'francecentral'
  'germanywestcentral'
  'norwayeast'
  'swedencentral'
  'switzerlandnorth'
  'polandcentral'
  'italynorth'
  'spaincentral'
]
var asiaRegions = [
  'eastasia'
  'southeastasia'
  'japaneast'
  'japanwest'
  'koreacentral'
  'centralindia'
  'southindia'
]
var australiaRegions = [
  'australiaeast'
  'australiasoutheast'
]
var customerDirectoryLocation = contains(europeRegions, location) ? 'Europe' : contains(asiaRegions, location) ? 'Asia Pacific' : contains(australiaRegions, location) ? 'Australia' : 'United States'
var customerCountryCode = customerDirectoryLocation == 'Europe' ? 'NL' : customerDirectoryLocation == 'Asia Pacific' ? 'SG' : customerDirectoryLocation == 'Australia' ? 'AU' : 'US'
var customerDirectoryDisplayName = customerDisplayName != '' ? customerDisplayName : envName
var compactEnvName = toLower(replace(envName, '-', ''))
var storageAccountName = '${take(compactEnvName, 16)}${subscriptionSuffix}'
var hostStorageAccountName = 'fn${take(compactEnvName, 14)}${subscriptionSuffix}'
var cosmosAccountName = '${envName}-${subscriptionSuffix}'
var functionAppName = '${envName}-${subscriptionSuffix}'
var aiAccountName = '${take(compactEnvName, 16)}-ai-${subscriptionSuffix}'
// Each object is one Foundry deployment and one AZURE_AI_MODELS entry.
// deploy.sh creates these one at a time after the environment deployment.
// A rejected model is skipped. It does not fail the environment.
var aiDeployments = [
  {
    name: 'claude-sonnet-5-5'
    format: 'Anthropic'
    modelName: 'claude-sonnet-5-5'
    version: '2'
    capacity: 10
  }
  {
    name: 'claude-haiku-5-5'
    format: 'Anthropic'
    modelName: 'claude-haiku-5-5'
    version: '2'
    capacity: 10
  }
  {
    name: 'DeepSeek-V3.2'
    format: 'DeepSeek'
    modelName: 'DeepSeek-V3.2'
    version: '1'
    capacity: 10
  }
  {
    name: 'gpt-5'
    format: 'OpenAI'
    modelName: 'gpt-5'
    version: '2025-08-07'
    capacity: 10
  }
]
var aiModelNames = [for item in aiDeployments: item.name]
var aiModels = join(aiModelNames, ',')

resource environment 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-${envName}'
  location: location
  tags: {
    env: envName
  }
}

module storage 'modules/storage.bicep' = {
  name: 'storage'
  scope: environment
  params: {
    location: location
    envName: envName
    storageAccountName: storageAccountName
  }
}

module cosmos 'modules/cosmos.bicep' = {
  name: 'cosmos'
  scope: environment
  params: {
    location: location
    envName: envName
    cosmosAccountName: cosmosAccountName
  }
}

module functionApp 'modules/function.bicep' = {
  name: 'function'
  scope: environment
  params: {
    location: location
    envName: envName
    hostStorageAccountName: hostStorageAccountName
    functionAppName: functionAppName
    cosmosAccountName: cosmos.outputs.cosmosAccountName
    cosmosEndpoint: cosmos.outputs.cosmosEndpoint
    cosmosDatabaseName: cosmos.outputs.databaseName
    localPrincipalId: localPrincipalId
    aiEndpoint: 'https://${aiAccountName}.services.ai.azure.com'
    aiModels: aiModels
    aiLocation: location
  }
}

module foundry 'modules/foundry.bicep' = {
  name: 'foundry'
  scope: environment
  params: {
    location: location
    envName: envName
    accountName: aiAccountName
    localPrincipalId: localPrincipalId
  }
  dependsOn: [
    functionApp
  ]
}

module peerApps 'modules/peer-function.bicep' = [for peer in peers: {
  name: 'peer-${peer.id}'
  scope: environment
  params: {
    location: location
    envName: envName
    peerId: peer.id
    identityName: peer.identityName
    planName: peer.planName
    workspaceName: peer.workspaceName
    insightsName: peer.insightsName
    hostStorageAccountName: peer.hostStorageAccountName
    functionAppName: peer.functionAppName
    cosmosAccountName: cosmos.outputs.cosmosAccountName
    cosmosEndpoint: cosmos.outputs.cosmosEndpoint
    cosmosDatabaseName: cosmos.outputs.databaseName
    dataStorageAccountName: storage.outputs.storageAccountName
    foundryAccountName: aiAccountName
    aiEndpoint: 'https://${aiAccountName}.services.ai.azure.com'
    aiModels: aiModels
    aiLocation: location
    instanceMemoryMB: peer.instanceMemoryMB
  }
  dependsOn: [
    foundry
  ]
}]

module entra 'modules/entra.bicep' = {
  name: 'entra'
  params: {
    envName: envName
    consoleRedirectUris: consoleRedirectUris
  }
}

module customers 'modules/external.bicep' = {
  name: 'customers'
  scope: environment
  params: {
    envName: envName
    directoryLocation: customerDirectoryLocation
    countryCode: customerCountryCode
    displayName: customerDirectoryDisplayName
  }
}

output resourceGroupName string = environment.name
output storageAccountName string = storage.outputs.storageAccountName
output blobEndpoint string = storage.outputs.blobEndpoint
output cosmosAccountName string = cosmos.outputs.cosmosAccountName
output cosmosEndpoint string = cosmos.outputs.cosmosEndpoint
output databaseName string = cosmos.outputs.databaseName
output functionAppName string = functionApp.outputs.functionAppName
output functionAppHostName string = functionApp.outputs.functionAppHostName
output hostStorageAccountName string = functionApp.outputs.hostStorageAccountName
output azureManagedIdentityClientId string = functionApp.outputs.identityClientId
output entraTenantId string = entra.outputs.entraTenantId
output entraClientId string = entra.outputs.entraClientId
output entraApplicationObjectId string = entra.outputs.entraApplicationObjectId
output entraAuthority string = entra.outputs.entraAuthority
output entraApiScope string = entra.outputs.entraApiScope
output customerTenantId string = customers.outputs.customerTenantId
output customerSubdomain string = customers.outputs.customerSubdomain
output customerTenantDomain string = customers.outputs.customerTenantDomain
output aiAccountName string = foundry.outputs.accountName
output aiEndpoint string = foundry.outputs.endpoint
output aiModels string = aiModels
output aiDeployments array = aiDeployments
output aiCountryCode string = customerCountryCode
output aiIndustry string = 'technology'
output peerFunctionApps array = [for i in range(0, length(peers)): {
  id: peers[i].id
  functionAppName: peerApps[i].outputs.functionAppName
  functionAppHostName: peerApps[i].outputs.functionAppHostName
  identityClientId: peerApps[i].outputs.identityClientId
}]
