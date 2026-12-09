// Subscription deployment. The app registration itself is a directory object, but the
// deployment record stays in the subscription. A tenant-scoped deployment needs
// Microsoft.Resources/deployments/write at the tenant root, which this account does not have.
//
// This app registration lives in the workforce tenant. It is not the customer
// user pool. Customers sign in through the app that deploy.sh registers inside
// the External ID tenant from modules/external.bicep. uniqueName keeps a second
// ./deploy.sh on this same workforce app.

targetScope = 'subscription'

extension microsoftGraphV1

@description('Environment name. Lowercase letters, numbers, and hyphens.')
param envName string

@description('Console redirect URIs. The local app serves the sign-in callback and the logout return on port 5174.')
param consoleRedirectUris array

var entraAppName = 'renglo-${envName}'
var graphAppId = '00000003-0000-0000-c000-000000000000'
var graphUserReadWriteAll = '741f803b-c850-494e-b5df-cde7c675a1ca'

resource entraApp 'Microsoft.Graph/applications@v1.0' = {
  uniqueName: entraAppName
  displayName: 'Renglo ${envName}'
  description: 'Renglo console and directory client for ${envName}.'
  signInAudience: 'AzureADMyOrg'
  spa: {
    redirectUris: consoleRedirectUris
  }
  optionalClaims: {
    idToken: [
      {
        name: 'preferred_username'
        essential: false
      }
      {
        name: 'email'
        essential: false
      }
      {
        name: 'given_name'
        essential: false
      }
      {
        name: 'family_name'
        essential: false
      }
    ]
    accessToken: [
      {
        name: 'preferred_username'
        essential: false
      }
      {
        name: 'email'
        essential: false
      }
      {
        name: 'given_name'
        essential: false
      }
      {
        name: 'family_name'
        essential: false
      }
    ]
  }
  requiredResourceAccess: [
    {
      resourceAppId: graphAppId
      resourceAccess: [
        {
          id: graphUserReadWriteAll
          type: 'Role'
        }
      ]
    }
  ]
  tags: [
    'renglo'
    envName
  ]
}

resource entraPrincipal 'Microsoft.Graph/servicePrincipals@v1.0' = {
  appId: entraApp.appId
}

output entraTenantId string = tenant().tenantId
output entraClientId string = entraApp.appId
output entraApplicationObjectId string = entraApp.id
output entraAuthority string = '${az.environment().authentication.loginEndpoint}${tenant().tenantId}'
output entraApiScope string = 'api://${entraApp.appId}/access_as_user'
