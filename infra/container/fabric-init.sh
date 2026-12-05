#!/usr/bin/env bash
set -euo pipefail

state=/fabric-state
channel=chainrag-channel
orderer_tls="$state/organizations/ordererOrganizations/example.com/orderers/orderer.example.com/tls"
contracts=(document_registry workspace_governance audit_registry)

if [[ ${1:-} == prepare ]]; then
  if [[ ! -f "$state/assets-ready" ]]; then
    if [[ ! -d "$state/organizations" ]]; then
      stage="$(mktemp -d "$state/identities.XXXXXX")"
      trap 'rm -rf "$stage"' EXIT
      cryptogen generate --config=/chainrag/infra/container/cryptogen.yaml --output="$stage/organizations"
      mv "$stage/organizations" "$state/organizations"
    fi
    FABRIC_CFG_PATH=/chainrag/infra/container configtxgen -profile ChainRAG \
      -channelID "$channel" -outputBlock "$state/$channel.block"
    for name in "${contracts[@]}"; do
      package="$(mktemp -d)"
      printf '{"address":"%s:9999","dial_timeout":"10s","tls_required":false}' "${name//_/-}" > "$package/connection.json"
      printf '{"type":"ccaas","label":"%s_1"}' "$name" > "$package/metadata.json"
      tar -C "$package" -czf "$package/code.tar.gz" connection.json
      tar -C "$package" -czf "$state/$name.tar.gz" metadata.json code.tar.gz
      peer lifecycle chaincode calculatepackageid "$state/$name.tar.gz" > "$state/$name.id"
      rm -r "$package"
    done
    touch "$state/assets-ready"
  fi
  if [[ ! -d "$state/organizations/peerOrganizations/org1.example.com/users/User1@org1.example.com/msp" ]]; then
    cryptogen extend --config=/chainrag/infra/container/cryptogen.yaml --input="$state/organizations"
  fi
  exit 0
fi

peer_env() {
  local org="$1" port="$2" domain="org$1.example.com"
  export CORE_PEER_LOCALMSPID="Org${org}MSP"
  export CORE_PEER_ADDRESS="peer0.$domain:$port"
  export CORE_PEER_MSPCONFIGPATH="$state/organizations/peerOrganizations/$domain/users/Admin@$domain/msp"
  export CORE_PEER_TLS_ROOTCERT_FILE="$state/organizations/peerOrganizations/$domain/peers/peer0.$domain/tls/ca.crt"
  export CORE_PEER_TLS_ENABLED=true
}

retry() {
  local attempt
  for attempt in {1..45}; do
    if "$@"; then return 0; fi
    sleep 2
  done
  return 1
}

orderer_admin=(osnadmin channel -o orderer.example.com:7053 --ca-file "$orderer_tls/ca.crt"
  --client-cert "$orderer_tls/server.crt" --client-key "$orderer_tls/server.key")
retry "${orderer_admin[@]}" list
if ! "${orderer_admin[@]}" list --channelID "$channel" | grep -q '"name":'; then
  "${orderer_admin[@]}" join --channelID "$channel" --config-block "$state/$channel.block"
fi

for org in 1 2; do
  if [[ "$org" == 1 ]]; then peer_env 1 7051; else peer_env 2 9051; fi
  retry peer channel list
  if ! peer channel list | grep -qx "$channel"; then
    peer channel join -b "$state/$channel.block"
  fi
done

orderer=(--orderer orderer.example.com:7050 --tls --cafile "$orderer_tls/ca.crt")
for name in "${contracts[@]}"; do
  peer_env 1 7051
  sequence=1
  release=1
  if [[ "$name" == audit_registry ]]; then sequence=2; release=2; fi
  committed="$(peer lifecycle chaincode querycommitted --channelID "$channel" --name "$name" 2>/dev/null || true)"
  if [[ "$name" == audit_registry && "$committed" == *"Version: 2,"* ]]; then continue; fi
  if [[ "$committed" =~ Sequence:[[:space:]]+([0-9]+) ]] && (( BASH_REMATCH[1] >= sequence )); then
    continue
  fi
  package_id="$(cat "$state/$name.id")"
  # A new channel starts at sequence 1. Existing audit registries upgrade to 2.
  if [[ -z "$committed" && "$name" == audit_registry ]]; then
    sequence=1
  fi
  for org in 1 2; do
    if [[ "$org" == 1 ]]; then peer_env 1 7051; else peer_env 2 9051; fi
    if ! peer lifecycle chaincode queryinstalled | grep -Fq "$package_id"; then
      peer lifecycle chaincode install "$state/$name.tar.gz"
    fi
    retry peer lifecycle chaincode approveformyorg "${orderer[@]}" --channelID "$channel" \
      --name "$name" --version "$release" --sequence "$sequence" --package-id "$package_id"
  done
  peer_env 1 7051
  peer lifecycle chaincode commit "${orderer[@]}" --channelID "$channel" --name "$name" --version "$release" --sequence "$sequence" \
    --peerAddresses peer0.org1.example.com:7051 --tlsRootCertFiles "$CORE_PEER_TLS_ROOTCERT_FILE" \
    --peerAddresses peer0.org2.example.com:9051 \
    --tlsRootCertFiles "$state/organizations/peerOrganizations/org2.example.com/peers/peer0.org2.example.com/tls/ca.crt"
done
peer lifecycle chaincode querycommitted --channelID "$channel"
