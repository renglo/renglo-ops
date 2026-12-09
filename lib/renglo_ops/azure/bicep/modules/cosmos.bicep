@description('Region of the environment resource group.')
param location string

@description('Environment name. Also the SQL database name.')
param envName string

@description('Globally unique serverless Cosmos account name.')
@minLength(3)
@maxLength(44)
param cosmosAccountName string

var containers = [
  {
    name: '${envName}_blueprints'
    partitionKey: '/irn'
    sortKey: '/version'
    indexedPaths: [
      '/irn/?'
      '/version/?'
    ]
  }
  {
    name: '${envName}_entities'
    partitionKey: '/index'
    sortKey: '/_id'
    indexedPaths: [
      '/index/?'
      '/_id/?'
    ]
  }
  {
    name: '${envName}_rel'
    partitionKey: '/index'
    sortKey: '/rel'
    indexedPaths: [
      '/index/?'
      '/rel/?'
    ]
  }
  {
    name: '${envName}_chat'
    partitionKey: '/index'
    sortKey: '/entity_index'
    indexedPaths: [
      '/index/?'
      '/entity_index/?'
    ]
  }
  {
    name: '${envName}_session'
    partitionKey: '/index'
    sortKey: '/entity_index'
    indexedPaths: [
      '/index/?'
      '/entity_index/?'
    ]
  }
  {
    name: '${envName}_search'
    partitionKey: '/index'
    sortKey: '/search_index'
    indexedPaths: [
      '/index/?'
      '/search_index/?'
    ]
  }
  {
    name: '${envName}_timeseries'
    partitionKey: '/index'
    sortKey: '/metric_index'
    indexedPaths: [
      '/index/?'
      '/metric_index/?'
    ]
  }
  {
    name: '${envName}_data'
    partitionKey: '/portfolio_index'
    sortKey: '/doc_index'
    indexedPaths: [
      '/portfolio_index/?'
      '/doc_index/?'
      '/geo_index/?'
      '/path_index/?'
      '/time_index/?'
    ]
  }
  {
    name: '${envName}_graph'
    partitionKey: '/graph_index'
    sortKey: '/forward_index'
    indexedPaths: [
      '/graph_index/?'
      '/forward_index/?'
      '/backward_index/?'
    ]
  }
]

resource account 'Microsoft.DocumentDB/databaseAccounts@2025-10-15' = {
  name: cosmosAccountName
  location: location
  tags: {
    env: envName
  }
  kind: 'GlobalDocumentDB'
  properties: {
    databaseAccountOfferType: 'Standard'
    capabilities: [
      {
        name: 'EnableServerless'
      }
    ]
    enableFreeTier: false
    consistencyPolicy: {
      defaultConsistencyLevel: 'Session'
    }
    locations: [
      {
        locationName: location
        failoverPriority: 0
        isZoneRedundant: false
      }
    ]
  }
}

resource database 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2025-10-15' = {
  parent: account
  name: envName
  properties: {
    resource: {
      id: envName
    }
    options: {}
  }
}

resource sqlContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2025-10-15' = [for container in containers: {
  parent: database
  name: container.name
  properties: {
    resource: {
      id: container.name
      partitionKey: {
        paths: [
          container.partitionKey
        ]
        kind: 'Hash'
        version: 2
      }
      uniqueKeyPolicy: {
        uniqueKeys: [
          {
            paths: [
              container.sortKey
            ]
          }
        ]
      }
      indexingPolicy: {
        indexingMode: 'consistent'
        automatic: true
        includedPaths: [for path in container.indexedPaths: {
          path: path
        }]
        excludedPaths: [
          {
            path: '/*'
          }
        ]
      }
    }
    options: {}
  }
}]

output cosmosAccountName string = account.name
output cosmosEndpoint string = account.properties.documentEndpoint
output databaseName string = database.name
