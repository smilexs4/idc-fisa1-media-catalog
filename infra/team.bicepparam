using 'main.bicep'

// Echipa 2 · Fișa 1
param echipa = 'E2'
param fisa = '1'

// Teammates (UTCN Entra ID object ids): Owner on the resource group + storage and Cosmos DB data roles.
// The person deploying passes their own id as operatorPrincipalId on the command line.
param teamPrincipalIds = [
  'b041d039-9851-4fdc-bc4f-43d8fe9308a2' // Sabo Loredana
  'e4e301b0-4bae-4abb-ba18-1c9aaa43d759' // Szekely Gian
]
