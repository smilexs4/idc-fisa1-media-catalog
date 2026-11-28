// Fisa 1 · media ingestion & cataloguing
// v1: the whole pipeline. v0 was the availability check on Azure for Students.
//   raw/ (ADLS Gen2) --BlobCreated--> Event Grid --> Function (Flex, Python) --> previews/ + Cosmos DB
//   Application Insights collects the Function logs. No keys in code: managed identity + RBAC.
// Power BI is SaaS (app.powerbi.com) and is not part of this template.
//
// Two passes: the Event Grid subscription can only point at a function that exists, so
//   1) deploy with deployEventSubscription=false, 2) deploy the code, 3) deploy again with true.
//
// Allowed regions on our Azure for Students subscription (policy, checked 28.11.2026):
//   francecentral, spaincentral, belgiumcentral, germanywestcentral, switzerlandnorth
// Deploy (from the project folder):
//   az group create -n rg-idc-check -l germanywestcentral --tags curs=IDC echipa=<echipa> fisa=1
//   az deployment group create -g rg-idc-check -f infra/main.bicep -p echipa=<echipa>

targetScope = 'resourceGroup'

@description('Region; must be one the Azure for Students policy allows')
param location string = resourceGroup().location

@description('Team label, used in the echipa tag (for example e3)')
param echipa string

@description('Project sheet number, used in the fisa tag')
param fisa string = '1'

@description('Python version of the Function App; matches the local Python')
param pythonVersion string = '3.14'

@description('Suffix that keeps resource names globally unique')
param suffix string = uniqueString(resourceGroup().id)

@description('Object id of the person who uploads test data and reads the catalog (az ad signed-in-user show --query id). Empty: no roles for people.')
param operatorPrincipalId string = ''

@description('Entra ID object ids of the teammates (az ad user show --id <upn> --query id). Each gets Owner on this resource group plus the storage and Cosmos DB data roles.')
param teamPrincipalIds array = []

@description('Create the Event Grid subscription raw/ -> Function. Only after the function code is deployed.')
param deployEventSubscription bool = false

var tags = {
  curs: 'IDC'
  echipa: echipa
  fisa: fisa
}

// ---------- ADLS Gen2: raw/ and previews/ ----------
resource st 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'stidc${suffix}'
  location: location
  tags: tags
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    isHnsEnabled: true
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: st
  name: 'default'
}

resource rawContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'raw'
}

resource previewsContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'previews'
}

resource packageContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'app-package'
}

// ---------- Event Grid: events of the storage account ----------
resource eventTopic 'Microsoft.EventGrid/systemTopics@2022-06-15' = {
  name: 'evgt-idc-${suffix}'
  location: location
  tags: tags
  properties: {
    source: st.id
    topicType: 'Microsoft.Storage.StorageAccounts'
  }
}

// ---------- Cosmos DB for NoSQL, serverless: the catalog (I1) ----------
resource cosmos 'Microsoft.DocumentDB/databaseAccounts@2024-05-15' = {
  name: 'cosmos-idc-${suffix}'
  location: location
  tags: tags
  kind: 'GlobalDocumentDB'
  properties: {
    databaseAccountOfferType: 'Standard'
    locations: [
      {
        locationName: location
        failoverPriority: 0
        isZoneRedundant: false
      }
    ]
    capabilities: [
      { name: 'EnableServerless' }
    ]
    consistencyPolicy: { defaultConsistencyLevel: 'Session' }
  }
}

resource catalogDb 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2024-05-15' = {
  parent: cosmos
  name: 'catalog'
  properties: {
    resource: { id: 'catalog' }
  }
}

// Partition key is a placeholder until we decide it (open question)
resource mediaContainer 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = {
  parent: catalogDb
  name: 'media'
  properties: {
    resource: {
      id: 'media'
      partitionKey: {
        paths: [ '/id' ]
        kind: 'Hash'
      }
    }
  }
}

// ---------- Logs: Log Analytics + Application Insights ----------
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-idc-${suffix}'
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource insights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-idc-${suffix}'
  location: location
  tags: tags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
  }
}

// ---------- Azure Functions, Flex Consumption, Python ----------
resource plan 'Microsoft.Web/serverfarms@2024-04-01' = {
  name: 'plan-idc-${suffix}'
  location: location
  tags: tags
  kind: 'functionapp'
  sku: {
    tier: 'FlexConsumption'
    name: 'FC1'
  }
  properties: {
    reserved: true
  }
}

resource func 'Microsoft.Web/sites@2024-04-01' = {
  name: 'func-idc-${suffix}'
  location: location
  tags: tags
  kind: 'functionapp,linux'
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      minTlsVersion: '1.2'
      appSettings: [
        { name: 'AzureWebJobsStorage__accountName', value: st.name }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: insights.properties.ConnectionString }
        { name: 'STORAGE_BLOB_URL', value: st.properties.primaryEndpoints.blob }
        { name: 'RAW_CONTAINER', value: rawContainer.name }
        { name: 'PREVIEW_CONTAINER', value: previewsContainer.name }
        { name: 'FILM_CATALOG_BLOB', value: 'catalog/filme.csv' }
        { name: 'COSMOS_ENDPOINT', value: cosmos.properties.documentEndpoint }
        { name: 'COSMOS_DATABASE', value: catalogDb.name }
        { name: 'COSMOS_CONTAINER', value: mediaContainer.name }
      ]
    }
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${st.properties.primaryEndpoints.blob}${packageContainer.name}'
          authentication: { type: 'SystemAssignedIdentity' }
        }
      }
      scaleAndConcurrency: {
        maximumInstanceCount: 40
        instanceMemoryMB: 2048
      }
      runtime: {
        name: 'python'
        version: pythonVersion
      }
    }
  }
}

// Managed identity: the Function reaches storage without keys
var storageBlobDataOwner = 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'

resource funcStorageRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(st.id, func.id, storageBlobDataOwner)
  scope: st
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataOwner)
    principalId: func.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

// Function -> Cosmos DB data plane (Cosmos has its own RBAC, separate from Azure roles)
var cosmosDataContributor = '00000000-0000-0000-0000-000000000002'

resource funcCosmosRole 'Microsoft.DocumentDB/databaseAccounts/sqlRoleAssignments@2024-05-15' = {
  parent: cosmos
  name: guid(cosmos.id, func.id, cosmosDataContributor)
  properties: {
    roleDefinitionId: '${cosmos.id}/sqlRoleDefinitions/${cosmosDataContributor}'
    principalId: func.identity.principalId
    scope: cosmos.id
  }
}

// ---------- the person running the tests: upload to storage, read the catalog ----------
var storageBlobDataContributor = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'

resource operatorStorageRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(operatorPrincipalId)) {
  name: guid(st.id, operatorPrincipalId, storageBlobDataContributor)
  scope: st
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataContributor)
    principalId: operatorPrincipalId
    principalType: 'User'
  }
}

resource operatorCosmosRole 'Microsoft.DocumentDB/databaseAccounts/sqlRoleAssignments@2024-05-15' = if (!empty(operatorPrincipalId)) {
  parent: cosmos
  name: guid(cosmos.id, operatorPrincipalId, cosmosDataContributor)
  properties: {
    roleDefinitionId: '${cosmos.id}/sqlRoleDefinitions/${cosmosDataContributor}'
    principalId: operatorPrincipalId
    scope: cosmos.id
  }
}

// ---------- teammates: manage the resource group, upload, read the catalog ----------
// Owner (not Contributor) on the resource group only: redeploying this template creates role assignments.
var owner = '8e3af657-a8ff-443c-a75c-2fe8c4bcb635'

resource teamOwner 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for id in teamPrincipalIds: {
  name: guid(resourceGroup().id, id, owner)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', owner)
    principalId: id
    principalType: 'User'
  }
}]

resource teamStorageRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for id in teamPrincipalIds: {
  name: guid(st.id, id, storageBlobDataContributor)
  scope: st
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', storageBlobDataContributor)
    principalId: id
    principalType: 'User'
  }
}]

resource teamCosmosRole 'Microsoft.DocumentDB/databaseAccounts/sqlRoleAssignments@2024-05-15' = [for id in teamPrincipalIds: {
  parent: cosmos
  name: guid(cosmos.id, id, cosmosDataContributor)
  properties: {
    roleDefinitionId: '${cosmos.id}/sqlRoleDefinitions/${cosmosDataContributor}'
    principalId: id
    scope: cosmos.id
  }
}]

// ---------- Event Grid: new file in raw/ -> the function (second pass) ----------
resource rawBlobCreated 'Microsoft.EventGrid/systemTopics/eventSubscriptions@2022-06-15' = if (deployEventSubscription) {
  parent: eventTopic
  name: 'raw-blob-created'
  properties: {
    destination: {
      endpointType: 'AzureFunction'
      properties: {
        resourceId: '${func.id}/functions/catalog_new_file'
        maxEventsPerBatch: 1
        preferredBatchSizeInKilobytes: 64
      }
    }
    filter: {
      includedEventTypes: [ 'Microsoft.Storage.BlobCreated' ]
      subjectBeginsWith: '/blobServices/default/containers/raw/'
    }
    eventDeliverySchema: 'EventGridSchema'
    retryPolicy: {
      maxDeliveryAttempts: 10
      eventTimeToLiveInMinutes: 1440
    }
  }
}

output storageAccount string = st.name
output eventGridTopic string = eventTopic.name
output cosmosAccount string = cosmos.name
output functionApp string = func.name
output cosmosEndpoint string = cosmos.properties.documentEndpoint
output appInsights string = insights.name
