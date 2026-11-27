package main

import (
	"strings"
	"testing"

	"github.com/hyperledger/fabric-chaincode-go/pkg/cid"
	"github.com/hyperledger/fabric-chaincode-go/shim"
	"github.com/hyperledger/fabric-chaincode-go/shimtest"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
	pb "github.com/hyperledger/fabric-protos-go/peer"
)

type client struct{ cid.ClientIdentity }

func (client) GetMSPID() (string, error) { return "Org1MSP", nil }

type registryStub struct {
	shim.ChaincodeStubInterface
	role string
}

func (s *registryStub) InvokeChaincode(_ string, args [][]byte, _ string) pb.Response {
	switch string(args[0]) {
	case "GetWorkspace":
		return shim.Success([]byte(`{"is_active":true}`))
	case "GetMember":
		return shim.Success([]byte(`{"status":"ACTIVE","role":"` + s.role + `"}`))
	case "GetDocumentVersion":
		return shim.Success([]byte(`{"workspace_id":"WS1","doc_id":"DOC1","version":"1"}`))
	default:
		return shim.Error("unexpected lookup")
	}
}

func TestAnchorIsScopedAndImmutable(t *testing.T) {
	contract := &AuditRegistry{}
	cc, err := contractapi.NewChaincode(contract)
	if err != nil {
		t.Fatal(err)
	}
	stub := shimtest.NewMockStub("audit_registry", cc)
	ctx := &contractapi.TransactionContext{}
	wrapper := &registryStub{ChaincodeStubInterface: stub, role: "Workspace Manager"}
	ctx.SetStub(wrapper)
	ctx.SetClientIdentity(client{})
	digest := strings.Repeat("a", 64)
	if _, err := contract.AnchorAttestation(ctx, digest, "WS1", "DOC1", "1", "auditor"); err == nil {
		t.Fatal("a Workspace Manager cannot anchor an attestation")
	}
	wrapper.role = "Auditor"
	if _, err := contract.AnchorAttestation(ctx, digest, "WS2", "DOC1", "1", "auditor"); err == nil {
		t.Fatal("cross-workspace anchor accepted")
	}
	stub.MockTransactionStart("original")
	first, err := contract.AnchorAttestation(ctx, digest, "WS1", "DOC1", "1", "auditor")
	stub.MockTransactionEnd("original")
	if err != nil || first.TxID != "original" {
		t.Fatalf("first anchor: %v %v", first, err)
	}
	stub.MockTransactionStart("retry")
	retry, err := contract.AnchorAttestation(ctx, digest, "WS1", "DOC1", "1", "auditor")
	stub.MockTransactionEnd("retry")
	if err != nil || retry.TxID != first.TxID {
		t.Fatalf("retry changed the original receipt: %v %v", retry, err)
	}
	if _, err := contract.AnchorAttestation(ctx, digest, "WS1", "DOC1", "1", "another"); err == nil {
		t.Fatal("changed audit scope accepted")
	}
}
