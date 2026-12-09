// Microsoft Foundry account. Chat models are deployed separately so one
// rejected model does not fail this account. The account kind is AIServices,
// so it can host any publisher in the Foundry catalog. Data-plane calls use
// Microsoft Entra. Keys are disabled on this account.

@description('Region of the environment resource group. The model version must be offered here.')
param location string

@description('Environment name, applied as a tag.')
param envName string

@description('Globally unique Foundry account name. Letters, numbers, and hyphens.')
@minLength(2)
@maxLength(64)
param accountName string

@description('Object id of the account that runs the app locally. Empty grants only the Function App identity.')
param localPrincipalId string = ''

var cognitiveServicesUserRoleId = 'a97b65f3-24c7-4388-baec-2e87135dc908' // Cognitive Services User

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: 'id-${envName}'
}

resource account 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: accountName
  location: location
  tags: {
    env: envName
  }
  sku: {
    name: 'S0'
  }
  kind: 'AIServices'
  properties: {
    customSubDomainName: accountName
    publicNetworkAccess: 'Enabled'
    disableLocalAuth: true
  }
}

resource functionUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(account.id, identity.id, cognitiveServicesUserRoleId)
  scope: account
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', cognitiveServicesUserRoleId)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource localUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(localPrincipalId)) {
  name: guid(account.id, localPrincipalId, cognitiveServicesUserRoleId)
  scope: account
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', cognitiveServicesUserRoleId)
    principalId: localPrincipalId
    principalType: 'User'
  }
}

output accountName string = account.name
output endpoint string = 'https://${account.name}.services.ai.azure.com'
