// One Microsoft Entra External ID tenant for this environment.
//
// This is the customer user pool. People who sign in to the application live
// here. They are not users of the workforce tenant that owns the subscription,
// and they receive no role on that subscription. A second environment deploys
// a second tenant, so its users are not visible to this one.
//
// The ARM resource name is the tenant's initial domain ({prefix}.onmicrosoft.com).
// CPIM preflight requires that suffix; the full name must fit the 26-character limit.
// Sign-in uses {prefix}.ciamlogin.com. The app registration is created inside this
// tenant by deploy.sh, because a subscription deployment is signed in to the workforce
// tenant and cannot register an app in the new directory.

targetScope = 'resourceGroup'

@description('Environment name. Lowercase letters, numbers, and hyphens.')
param envName string

@description('Data location of the customer directory. United States, Europe, Asia Pacific, or Australia.')
@allowed([
  'United States'
  'Europe'
  'Asia Pacific'
  'Australia'
])
param directoryLocation string

@description('Country code stored on the customer directory. US, NL, SG, or AU.')
param countryCode string

@description('Name shown on the customer sign-in page. Set when this directory is created.')
@minLength(1)
@maxLength(64)
param displayName string

var subdomainBase = toLower(replace(envName, '-', ''))
// {prefix}.onmicrosoft.com length must be <= 26 (Azure constraint on this resource name).
var maxSubdomainLen = 26 - length('.onmicrosoft.com')
var ciamSubdomain = length(subdomainBase) > maxSubdomainLen ? substring(subdomainBase, 0, maxSubdomainLen) : subdomainBase
var initialDomain = '${ciamSubdomain}.onmicrosoft.com'

resource customers 'Microsoft.AzureActiveDirectory/ciamDirectories@2023-05-17-preview' = {
  name: initialDomain
  location: directoryLocation
  tags: {
    env: envName
  }
  sku: {
    // ARM accepts Base for new External ID directories; Standard is rejected (preflight).
    name: 'Base'
    tier: 'A0'
  }
  properties: {
    createTenantProperties: {
      displayName: displayName
      countryCode: countryCode
    }
  }
}

output customerSubdomain string = ciamSubdomain
output customerTenantId string = customers.properties.tenantId
output customerTenantDomain string = initialDomain
