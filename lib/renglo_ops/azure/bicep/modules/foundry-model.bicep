// One Foundry chat deployment. deploy.sh runs this once per model so a
// rejection does not fail the environment deployment or the other models.

@description('Foundry account that will host this deployment.')
param accountName string

@description('Deployment name. This is the id the app sends as the model.')
param deploymentName string

@description('Publisher in the Foundry catalog, such as Anthropic, DeepSeek, or OpenAI.')
param format string

@description('Catalog model name.')
param modelName string

@description('Catalog model version.')
param version string

@description('Throughput in thousands of tokens per minute.')
param capacity int

@description('Legal name sent with an Anthropic deployment.')
param organizationName string = ''

@description('Two-letter country code for an Anthropic deployment.')
param countryCode string = ''

@description('Industry for an Anthropic deployment. Lowercase catalog value.')
param industry string = ''

resource account 'Microsoft.CognitiveServices/accounts@2024-10-01' existing = {
  name: accountName
}

resource modelDeployment 'Microsoft.CognitiveServices/accounts/deployments@2025-10-01-preview' = {
  parent: account
  name: deploymentName
  sku: {
    name: 'GlobalStandard'
    capacity: capacity
  }
  properties: union({
    model: {
      format: format
      name: modelName
      version: version
    }
  }, format == 'Anthropic' ? {
    modelProviderData: {
      organizationName: organizationName
      countryCode: countryCode
      industry: industry
    }
  } : {})
}
