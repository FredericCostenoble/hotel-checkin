// Azure-omgeving voor de check-in-automatisatie, één per omgeving (TST of PRD).
// Gedeeld door alle hotels: wat per hotel verschilt staat in config/hotels/<hotel_id>.toml
// en in Key Vault (<hotel_id>-<naam>).
//
// Zo goedkoop mogelijk:
// - Static Web Apps Free (alleen de pagina's van het formulier, geen gegevens)
// - Functions Flex Consumption: processen en de API van het formulier (geen vaste kost)
// - Table Storage (centen per maand)
// - Log Analytics met dagelijkse limiet, 30 dagen bewaring
// - Budgetmelding per resource group
//
// De Lighthouse-robot (Container Apps Job) komt erbij zodra het Lighthouse-bouwblok klaar is.

targetScope = 'resourceGroup'

@allowed(['tst', 'prd'])
param env string

@description('Regio voor alle gegevens en verwerking (opslag, Function App, Key Vault, logging).')
param location string

// Waarschuwingsregels (scheduledQueryRules) bestaan niet in Belgium Central, en West Europe neemt geen
// nieuwe klanten meer aan: daarom Sweden Central. De regel bevat alleen de zoekopdracht en de ontvangers,
// geen gastgegevens; ze leest Application Insights in Belgium Central.
param alertLocation string = 'swedencentral'

@description('Regio van de Static Web App (alleen pagina\'s, geen gegevens; beperkt aantal regio\'s).')
param swaLocation string

@description('Extra adressen die de API mogen aanroepen, met komma\'s, bv. https://checkin.hotellucca.be')
param formOrigins string = ''

@description('Eigen adres van het formulier, bv. checkin.hotellucca.be (leeg = standaardadres van Azure). De CNAME moet eerst bestaan.')
param customDomain string = ''

@description('Client-id van de app registration voor de login op de opvolgpagina (leeg = opvolgpagina dicht).')
param adminClientId string = ''

@description('Waar budgetmeldingen naartoe gaan.')
param alertEmail string

@description('Adressen van de hotels voor de waarschuwingen van Azure (komma ertussen), naast alertEmail: [bewaking] email uit elk hotelbestand (infra/alert_emails.py, bij de uitrol).')
param alertExtraEmails string = ''

@description('Waarschuwingen van Azure als de Function App niets meer doet of steeds faalt. Standaard alleen in PRD (kost een klein bedrag per regel per maand).')
param appAlerts bool = env == 'prd'

// Waarschuwingsmails van Azure staan uit: één mail per dag, 's ochtends, uit de bewaking (processes/oversight.py).
// Aan te zetten met alertMails=true als het ooit nodig is.
param alertMails bool = false

@description('Maandbudget in de munt van het abonnement. 0 = geen budgetmelding.')
param budgetAmount int = 0

@description('Eerste dag van een maand, niet in het verleden bij de eerste deployment.')
param budgetStartDate string = '2026-10-01'


@description('Maximaal aantal GB logging per dag (als tekst, bv. 0.1).')
param logDailyCapGb string = '0.1'

@description('Object-id van de beheerder die secrets in Key Vault mag zetten (leeg = geen).')
param kvAdminObjectId string = ''

@description('Image van de robot (bv. acr.azurecr.io/hotel-checkin-robot:<sha>). Leeg = geen robot.')
param robotImage string = ''

@description('Naam en resource group van het gedeelde containerregister (infra/registry.bicep).')
param acrName string = ''
param acrResourceGroup string = ''


@description('Id van de rol waarmee de Function App de robot mag starten (Container Apps Jobs Operator). Leeg = geen knop.')
param robotStarterRoleId string = ''

@description('Regio van de robot (Container Apps). Standaard dezelfde als de gegevens.')
param robotLocation string = location

param mailSender string = 'checkin@hotellucca.be'

@description('Geheugen per instantie van de Function App (Flex Consumption: 512, 2048 of 4096 MB). 2048 = 1 processorkern (aanbevolen door Microsoft); 512 is maar een kwart kern en maakt de monitor traag.')
@allowed([512, 2048, 4096])
param funcMemoryMB int = 2048

@description('Maximaal aantal instanties van de Function App. Begrenst de kost, ook bij misbruik van het open check-in-formulier.')
@minValue(1)
param funcMaxInstances int = 10

@description('Aantal aanvragen dat één instantie tegelijk afhandelt. Python staat standaard op 1: dan wachten de 6 tot 8 aanvragen die de monitor bij het openen doet op elkaar, of start er telkens een nieuwe (koude) instantie.')
@minValue(1)
param funcHttpConcurrency int = 8

@description('Object id van de Entra-beheerder van de SQL-server (de identiteit van de uitrol). Leeg = geen database.')
param sqlAdminObjectId string = ''

@description('Naam van die beheerder zoals SQL hem toont')
param sqlAdminName string = 'github-deploy'

@description('Regio van de SQL-server (standaard dezelfde als de rest)')
param sqlLocation string = location

var suffix = take(uniqueString(resourceGroup().id), 6)
var tags = { app: 'hotel-checkin', env: env }
var tables = ['Reservations', 'Messages', 'MarketingOptOut', 'RobotRuns']

var roles = {
  blobOwner: 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'
  tableContributor: '0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3'
  queueContributor: '974c5e8b-45b9-4653-ba55-5f855dd0fb88'
  kvSecretsUser: '4633458b-17de-408a-b874-0445c86b69e6'
  kvSecretsOfficer: 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7'
}

// Opslag: tabellen met gastgegevens en de deploymentpakketten van de Function App
resource st 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'stcheckin${env}${suffix}'
  location: location
  tags: tags
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    allowBlobPublicAccess: false
    // Alleen toegang met managed identity, geen opslagsleutels
    allowSharedKeyAccess: false
    accessTier: 'Hot'
  }
}

resource blobSvc 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: st
  name: 'default'
}

resource deployContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobSvc
  name: 'deployments'
}

resource tableSvc 'Microsoft.Storage/storageAccounts/tableServices@2023-05-01' = {
  parent: st
  name: 'default'
}

resource tbl 'Microsoft.Storage/storageAccounts/tableServices/tables@2023-05-01' = [
  for t in tables: {
    parent: tableSvc
    name: t
  }
]

// Logging met dagelijkse limiet
resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-checkin-${env}'
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    workspaceCapping: { dailyQuotaGb: json(logDailyCapGb) }
  }
}

resource appi 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-checkin-${env}'
  location: location
  tags: tags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: law.id
  }
}

// Secrets (Lighthouse, Salto, Twilio, ...), per hotel als <hotel_id>-<naam>
resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: 'kv-checkin-${env}-${suffix}'
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    softDeleteRetentionInDays: 7
    publicNetworkAccess: 'Enabled'
  }
}

// Aparte kluis voor wat de robot zelf schrijft (sessiecookies van Lighthouse, <hotel_id>-lighthouse-session).
// De robot mag hier schrijven, in kv-checkin alleen lezen. De Function App kan hier niet bij.
resource kvSession 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: 'kv-session-${env}-${suffix}'
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    softDeleteRetentionInDays: 7
    publicNetworkAccess: 'Enabled'
  }
}

// Pagina's van het formulier checkin.<hotel> (de API zit in de Function App)
resource swa 'Microsoft.Web/staticSites@2023-12-01' = {
  name: 'swa-checkin-${env}'
  location: swaLocation
  tags: tags
  sku: { name: 'Free', tier: 'Free' }
  properties: {}
}

resource swaDomain 'Microsoft.Web/staticSites/customDomains@2023-12-01' = if (!empty(customDomain)) {
  parent: swa
  name: empty(customDomain) ? 'none' : customDomain
  properties: {}
}

var formHost = empty(customDomain) ? swa.properties.defaultHostname : customDomain

var allowedOrigins = concat(
  ['https://${swa.properties.defaultHostname}'],
  empty(customDomain) ? [] : ['https://${customDomain}'],
  filter(map(split(formOrigins, ','), o => trim(o)), o => !empty(o))
)

// Function App: processen (timer, later Salto en berichten) en de API van het formulier
resource plan 'Microsoft.Web/serverfarms@2024-04-01' = {
  name: 'asp-checkin-${env}'
  location: location
  tags: tags
  kind: 'functionapp'
  sku: { tier: 'FlexConsumption', name: 'FC1' }
  properties: { reserved: true }
}

// ---------------------------------------------------------------- Azure SQL: kern van de eigen Reservation Manager
// Basic (5 DTU, 2 GB, ~5 USD/maand). Alleen Entra-aanmelding, geen wachtwoorden. De Function App en de robot melden
// aan met hun managed identity; de uitrol (deploy.yml, db/migrate.py) maakt de tabellen en hun gebruikers.

var withSql = !empty(sqlAdminObjectId)
var sqlName = 'sql-checkin-${env}-${suffix}'
var sqlFqdn = withSql ? '${sqlName}${environment().suffixes.sqlServerHostname}' : ''
var sqlDbName = 'checkin'

resource funcSqlId 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = if (withSql) {
  name: 'id-checkin-func-${env}'
  location: location
  tags: tags
}

resource sql 'Microsoft.Sql/servers@2023-08-01-preview' = if (withSql) {
  name: sqlName
  location: sqlLocation
  tags: tags
  properties: {
    minimalTlsVersion: '1.2'
    publicNetworkAccess: 'Enabled'
    administrators: {
      administratorType: 'ActiveDirectory'
      azureADOnlyAuthentication: true
      login: sqlAdminName
      sid: sqlAdminObjectId
      tenantId: tenant().tenantId
      principalType: 'Application'
    }
  }
}

// Alleen diensten in Azure (Function App, robot); de uitrol zet tijdelijk een eigen regel voor zijn IP-adres
resource sqlFwAzure 'Microsoft.Sql/servers/firewallRules@2023-08-01-preview' = if (withSql) {
  parent: sql
  name: 'AllowAllWindowsAzureIps'
  properties: { startIpAddress: '0.0.0.0', endIpAddress: '0.0.0.0' }
}

resource sqlDb 'Microsoft.Sql/servers/databases@2023-08-01-preview' = if (withSql) {
  parent: sql
  name: sqlDbName
  location: sqlLocation
  tags: tags
  sku: { name: 'Basic', tier: 'Basic', capacity: 5 }
  properties: {
    maxSizeBytes: 2147483648
  }
}

var funcSettings = filter(
  items({
    AzureWebJobsStorage__accountName: st.name
    APPLICATIONINSIGHTS_CONNECTION_STRING: appi.properties.ConnectionString
    APP_ENV: env
    KEY_VAULT_URL: kv.properties.vaultUri
    // Monitor, pagina Technisch: rollen van de aangemelde gebruiker op deze Key Vault nagaan (admin/secrets.py)
    KEY_VAULT_ID: kv.id
    STORAGE_TABLE_ENDPOINT: st.properties.primaryEndpoints.table
    MAIL_SENDER: mailSender
    // Threads voor gelijktijdige aanvragen (zie funcHttpConcurrency); de code wacht vooral op opslag en Key Vault
    PYTHON_THREADPOOL_THREAD_COUNT: string(funcHttpConcurrency)
    ADMIN_AUTH: empty(adminClientId) ? '' : 'easyauth'
    ROBOT_JOB_ID: empty(robotImage) ? '' : robotJob.id
    ROBOT_IMAGE: robotImage
    // In TST wijzen de links in de mails naar het testformulier
    CHECKIN_FORM_URL: env == 'prd' ? '' : 'https://${formHost}/?r={token}'
    // Azure SQL (db/__init__.py); leeg = alles in Table Storage
    SQL_SERVER: sqlFqdn
    SQL_DATABASE: withSql ? sqlDbName : ''
    SQL_CLIENT_ID: withSql ? funcSqlId!.properties.clientId : ''
  }),
  s => !empty(s.value)
)

resource func 'Microsoft.Web/sites@2024-04-01' = {
  name: 'func-checkin-${env}-${suffix}'
  location: location
  tags: tags
  kind: 'functionapp,linux'
  identity: withSql ? {
    type: 'SystemAssigned, UserAssigned'
    userAssignedIdentities: { '${funcSqlId.id}': {} }
  } : { type: 'SystemAssigned' }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      minTlsVersion: '1.2'
      cors: { allowedOrigins: allowedOrigins }
      appSettings: map(funcSettings, s => { name: s.key, value: s.value })
    }
    functionAppConfig: {
      deployment: {
        storage: {
          type: 'blobContainer'
          value: '${st.properties.primaryEndpoints.blob}${deployContainer.name}'
          authentication: { type: 'SystemAssignedIdentity' }
        }
      }
      scaleAndConcurrency: {
        maximumInstanceCount: funcMaxInstances
        instanceMemoryMB: funcMemoryMB
        triggers: { http: { perInstanceConcurrency: funcHttpConcurrency } }
      }
      runtime: { name: 'python', version: '3.12' }
    }
  }
}

// Rechten van de Function App (managed identity, geen sleutels)
var storageRoles = [roles.blobOwner, roles.tableContributor, roles.queueContributor]

// Ingebouwde Microsoft-login voor de opvolgpagina. Anoniem blijft toegelaten (check-in-API voor
// gasten); de code van de opvolgpagina eist zelf een aangemelde gebruiker.
// Wie mag aanmelden, wordt beperkt in de app registration (toewijzing verplicht, zie setup-admin.sh).
resource funcAuth 'Microsoft.Web/sites/config@2024-04-01' = if (!empty(adminClientId)) {
  parent: func
  name: 'authsettingsV2'
  properties: {
    platform: { enabled: true }
    globalValidation: {
      requireAuthentication: false
      unauthenticatedClientAction: 'AllowAnonymous'
    }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: adminClientId
          openIdIssuer: '${environment().authentication.loginEndpoint}${tenant().tenantId}/v2.0'
        }
        validation: { allowedAudiences: [adminClientId, 'api://${adminClientId}'] }
        // Altijd vragen welk account (in de browser zijn vaak meerdere accounts aangemeld)
        login: { loginParameters: ['prompt=select_account'] }
      }
    }
    login: { tokenStore: { enabled: false } }
  }
}

resource raStorage 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for r in storageRoles: {
    scope: st
    name: guid(st.id, func.id, r)
    properties: {
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', r)
      principalId: func.identity.principalId
      principalType: 'ServicePrincipal'
    }
  }
]

resource raKvFunc 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, func.id, roles.kvSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsUser)
    principalId: func.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

// Monitor, pagina Technisch: geheimen wijzigen (alleen voor wie zelf een rol op de Key Vault heeft) en die rollen
// lezen (Reader op de Key Vault).
resource raKvFuncWrite 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, func.id, roles.kvSecretsOfficer)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsOfficer)
    principalId: func.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

resource raKvFuncReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, func.id, 'reader')
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'acdd72a7-3385-48ef-bd42-f606fba81ae7')
    principalId: func.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

resource raKvAdmin 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(kvAdminObjectId)) {
  scope: kv
  name: guid(kv.id, kvAdminObjectId, roles.kvSecretsOfficer)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsOfficer)
    principalId: kvAdminObjectId
    principalType: 'User'
  }
}

// Budgetmelding: 80 procent effectief verbruikt of 100 procent verwacht
resource budget 'Microsoft.Consumption/budgets@2023-11-01' = if (budgetAmount > 0) {
  name: 'budget-checkin-${env}'
  properties: {
    category: 'Cost'
    amount: budgetAmount
    timeGrain: 'Monthly'
    timePeriod: { startDate: budgetStartDate }
    notifications: {
      actual80: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 80
        thresholdType: 'Actual'
        contactEmails: [alertEmail]
      }
      forecast100: {
        enabled: true
        operator: 'GreaterThan'
        threshold: 100
        thresholdType: 'Forecasted'
        contactEmails: [alertEmail]
      }
    }
  }
}

// ---------------------------------------------------------------- robot (Lighthouse)
// Container Apps Job met Chromium, op schema en op vraag (knop op de opvolgpagina).
// Leest Lighthouse alleen. Rechten via een eigen managed identity, geen sleutels.

var withRobot = !empty(robotImage)

resource robotId 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = if (withRobot) {
  name: 'id-checkin-robot-${env}'
  location: location
  tags: tags
}

module robotAcrPull 'acr-pull.bicep' = if (withRobot) {
  name: 'robot-acrpull-${env}'
  scope: resourceGroup(acrResourceGroup)
  params: {
    acrName: acrName
    principalId: robotId!.properties.principalId
  }
}

resource raRobotTables 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (withRobot) {
  scope: st
  name: guid(st.id, 'robot', roles.tableContributor)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.tableContributor)
    principalId: robotId!.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource raRobotKv 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (withRobot) {
  scope: kv
  name: guid(kv.id, 'robot', roles.kvSecretsUser)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsUser)
    principalId: robotId!.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource raRobotKvSession 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (withRobot) {
  scope: kvSession
  name: guid(kvSession.id, 'robot', roles.kvSecretsOfficer)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsOfficer)
    principalId: robotId!.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource cae 'Microsoft.App/managedEnvironments@2024-03-01' = if (withRobot) {
  name: 'cae-checkin-${env}'
  location: robotLocation
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: law.properties.customerId
        sharedKey: law.listKeys().primarySharedKey
      }
    }
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
  }
}

resource robotJob 'Microsoft.App/jobs@2024-03-01' = if (withRobot) {
  name: 'job-checkin-robot-${env}'
  location: robotLocation
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${robotId.id}': {} }
  }
  dependsOn: [robotAcrPull, raRobotTables, raRobotKv, raRobotKvSession]
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      // Geen eigen schema: de Function App start de robot (meldingsmail, lijsten, knop, en als vangnet om de
      // [robot] check_minutes, processes/robot_schedule.py). Zo start er nooit een container om niets te doen.
      triggerType: 'Manual'
      replicaTimeout: 1800  // harde grens; de robot zelf stopt na 25 minuten (core/run_context.py)
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      registries: [{ server: '${acrName}.azurecr.io', identity: robotId.id }]
    }
    template: {
      containers: [
        {
          name: 'robot'
          image: robotImage
          resources: { cpu: json('1.0'), memory: '2Gi' }
          env: concat([
            { name: 'APP_ENV', value: env }
            { name: 'ROBOT_MANUAL', value: '1' }  // altijd gestart door de Function App: elke start leest alle hotels
            { name: 'KEY_VAULT_URL', value: kv.properties.vaultUri }
            { name: 'SESSION_VAULT_URL', value: kvSession.properties.vaultUri }
            { name: 'STORAGE_TABLE_ENDPOINT', value: st.properties.primaryEndpoints.table }
            { name: 'AZURE_CLIENT_ID', value: robotId!.properties.clientId }
          ], withSql ? [
            { name: 'SQL_SERVER', value: sqlFqdn }
            { name: 'SQL_DATABASE', value: sqlDbName }
            { name: 'SQL_CLIENT_ID', value: robotId!.properties.clientId }
          ] : [])
        }
      ]
    }
  }
}

// De Function App mag de robot starten (knop op de opvolgpagina)
resource raFuncRobot 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (withRobot && !empty(robotStarterRoleId)) {
  scope: robotJob
  name: guid(robotJob.id, func.id, robotStarterRoleId)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', robotStarterRoleId)
    principalId: func.identity.principalId
    principalType: 'ServicePrincipal'
  }
}

output functionAppName string = func.name
output staticWebAppName string = swa.name
output staticWebAppHost string = swa.properties.defaultHostname
output formUrl string = 'https://${formHost}'
output functionAppHost string = func.properties.defaultHostName
output adminUrl string = 'https://${func.properties.defaultHostName}/monitor/'
output keyVaultName string = kv.name
output storageAccountName string = st.name

// ---------------------------------------------------------------- waarschuwingen van Azure
// Platform gedeeld door alle hotels: naar de beheerder (alertEmail) en naar elk hotel ([bewaking] email).
// Los van onze eigen code (processes/oversight.py): ook als de Function App helemaal stilvalt of steeds
// faalt, komt er een mail. Timers draaien elke minuut (mail_trigger) en elke 2 minuten (send_messages);
// aanvragen worden in Application Insights niet uitgedund (host.json, excludedTypes Request).

var alertReceivers = filter(union([alertEmail], empty(alertExtraEmails) ? [] : split(replace(alertExtraEmails, ' ', ''), ',')), e => !empty(e))

resource alertGroup 'Microsoft.Insights/actionGroups@2023-01-01' = if (appAlerts) {
  name: 'ag-checkin-${env}'
  location: 'global'
  tags: tags
  properties: {
    groupShortName: 'checkin${env}'
    enabled: true
    emailReceivers: [for (mail, i) in alertReceivers: {
      name: 'mail${i}'
      emailAddress: mail
      useCommonAlertSchema: true
    }]
  }
}

resource alertSilent 'Microsoft.Insights/scheduledQueryRules@2023-03-15-preview' = if (appAlerts) {
  name: 'alert-checkin-${env}-stil'
  location: alertLocation
  tags: tags
  properties: {
    displayName: 'Check-in ${env}: Function App doet niets meer'
    description: 'In 30 minuten geen enkele run van mail_trigger of send_messages. Berichten en meldingen worden niet meer verwerkt.'
    severity: 1
    enabled: alertMails
    scopes: [appi.id]
    evaluationFrequency: 'PT15M'
    windowSize: 'PT30M'
    criteria: {
      allOf: [
        {
          query: 'requests | where name in ("mail_trigger", "send_messages")'
          timeAggregation: 'Count'
          operator: 'LessThan'
          threshold: 1
          failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
        }
      ]
    }
    autoMitigate: true
    actions: { actionGroups: [alertGroup.id] }
  }
}

resource alertFailing 'Microsoft.Insights/scheduledQueryRules@2023-03-15-preview' = if (appAlerts) {
  name: 'alert-checkin-${env}-fouten'
  location: alertLocation
  tags: tags
  properties: {
    displayName: 'Check-in ${env}: Function App faalt herhaaldelijk'
    description: 'Meer dan 10 mislukte runs of aanvragen in een uur (bv. geen toegang meer tot de opslag of Key Vault).'
    severity: 2
    enabled: alertMails
    scopes: [appi.id]
    evaluationFrequency: 'PT1H'
    windowSize: 'PT1H'
    criteria: {
      allOf: [
        {
          query: 'requests | where success == false'
          timeAggregation: 'Count'
          operator: 'GreaterThan'
          threshold: 10
          failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
        }
      ]
    }
    autoMitigate: true
    actions: { actionGroups: [alertGroup.id] }
  }
}
output sqlServerName string = withSql ? sqlName : ''
output sqlFuncIdentityName string = withSql ? funcSqlId.name : ''
output sqlFuncClientId string = withSql ? funcSqlId!.properties.clientId : ''
output sqlRobotIdentityName string = withSql && withRobot ? robotId.name : ''
output sqlRobotClientId string = withSql && withRobot ? robotId!.properties.clientId : ''
