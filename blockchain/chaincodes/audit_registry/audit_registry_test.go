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

func TestQueryAnchorCannotBeOverwritten(t *testing.T) {
	contract := &AuditRegistry{}
	stub := shimtest.NewMockStub("audit_registry", nil)
	ctx := &contractapi.TransactionContext{}
	wrapper := &registryStub{ChaincodeStubInterface: stub, role: "End User"}
	ctx.SetStub(wrapper)
	ctx.SetClientIdentity(client{})
	id := "7ff4d494-8e56-418e-8edf-b2cd7cb63bf9"
	digest := strings.Repeat("a", 64)
	if _, err := contract.AnchorQueryLog(ctx, id, "WS1", digest, "reader"); err == nil {
		t.Fatal("an End User cannot anchor a query")
	}
	wrapper.role = "Auditor"
	stub.MockTransactionStart("original")
	anchor, err := contract.AnchorQueryLog(ctx, id, "WS1", digest, "auditor")
	stub.MockTransactionEnd("original")
	if err != nil || anchor.TxID != "original" {
		t.Fatalf("first anchor: %v %v", anchor, err)
	}
	for _, args := range [][2]string{{"WS1", strings.Repeat("b", 64)}, {"WS2", digest}} {
		if _, err := contract.AnchorQueryLog(ctx, id, args[0], args[1], "auditor"); err == nil {
			t.Fatal("existing query anchor was overwritten")
		}
	}
	retry, err := contract.AnchorQueryLog(ctx, id, "WS1", digest, "auditor")
	if err != nil || retry.TxID != anchor.TxID {
		t.Fatalf("retry changed the transaction: %v %v", retry, err)
	}
}

func TestReportAnchorPreservesAuditorAndScope(t *testing.T) {
	contract := &AuditRegistry{}
	stub := shimtest.NewMockStub("audit_registry", nil)
	ctx := &contractapi.TransactionContext{}
	wrapper := &registryStub{ChaincodeStubInterface: stub, role: "End User"}
	ctx.SetStub(wrapper)
	ctx.SetClientIdentity(client{})
	id := "7ff4d494-8e56-418e-8edf-b2cd7cb63bf9"
	cid := "Qm" + strings.Repeat("a", 44)
	digest := strings.Repeat("b", 64)
	key := strings.Repeat("c", 64)
	scope := `["FIN","HR"]`
	if _, err := contract.AnchorReport(ctx, id, "actor", scope, cid, digest, key); err == nil {
		t.Fatal("non-auditor was accepted")
	}
	wrapper.role = "Auditor"
	stub.MockTransactionStart("report-tx")
	anchor, err := contract.AnchorReport(ctx, id, "actor", scope, cid, digest, key)
	stub.MockTransactionEnd("report-tx")
	if err != nil || anchor.TxID != "report-tx" || len(anchor.WorkspaceIDs) != 2 {
		t.Fatalf("anchor: %v %v", anchor, err)
	}
	if _, err := contract.AnchorReport(ctx, id, "actor", `["FIN"]`, cid, digest, key); err == nil {
		t.Fatal("existing report scope was changed")
	}
	rows, err := contract.ListReports(ctx, "actor")
	if err != nil || len(rows) != 1 || rows[0].TxID != "report-tx" {
		t.Fatalf("auditor index: %v %v", rows, err)
	}
	rows, err = contract.ListReports(ctx, "other")
	if err != nil || len(rows) != 0 {
		t.Fatalf("unrelated auditor index: %v %v", rows, err)
	}
}

func TestReadQueryAnchorRecordedBeforeActorWasStored(t *testing.T) {
	cc, err := contractapi.NewChaincode(&AuditRegistry{})
	if err != nil {
		t.Fatal(err)
	}
	stub := shimtest.NewMockStub("audit_registry", cc)
	key := "QUERY_AUDIT_238b2c82-9eae-492f-b09c-29d7ae128db9"
	original := `{"query_id":"238b2c82-9eae-492f-b09c-29d7ae128db9","workspace_id":"WS1","log_sha256":"` + strings.Repeat("a", 64) + `","tx_id":"original-tx"}`
	stub.MockTransactionStart("setup")
	if err := stub.PutState(key, []byte(original)); err != nil {
		t.Fatal(err)
	}
	stub.MockTransactionEnd("setup")

	response := stub.MockInvoke("read", [][]byte{[]byte("GetQueryAnchor"), []byte("238b2c82-9eae-492f-b09c-29d7ae128db9")})
	if response.Status != shim.OK || !strings.Contains(string(response.Payload), `"tx_id":"original-tx"`) {
		t.Fatalf("legacy anchor could not be read: %+v", response)
	}
	if string(stub.State[key]) != original {
		t.Fatal("reading the anchor changed the original record")
	}
}
