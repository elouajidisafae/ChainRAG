package main

import (
	"crypto/x509"
	"crypto/x509/pkix"
	"testing"

	"github.com/hyperledger/fabric-chaincode-go/pkg/cid"
	"github.com/hyperledger/fabric-chaincode-go/shim"
	"github.com/hyperledger/fabric-chaincode-go/shimtest"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
	pb "github.com/hyperledger/fabric-protos-go/peer"
)

type reviewIdentity struct {
	cid.ClientIdentity
	id string
	ou string
}

func (reviewIdentity) GetMSPID() (string, error) { return "Org1MSP", nil }

func (r reviewIdentity) GetX509Certificate() (*x509.Certificate, error) {
	return &x509.Certificate{Subject: pkix.Name{OrganizationalUnit: []string{r.ou}}}, nil
}

func (r reviewIdentity) GetAttributeValue(name string) (string, bool, error) {
	return r.id, name == "app_user_id" && r.id != "", nil
}

type reviewStub struct {
	shim.ChaincodeStubInterface
	role string
}

func (r *reviewStub) InvokeChaincode(_ string, args [][]byte, _ string) pb.Response {
	switch string(args[0]) {
	case "GetWorkspace":
		return shim.Success([]byte(`{"is_active":true}`))
	case "GetMember":
		return shim.Success([]byte(`{"status":"ACTIVE","role":"` + r.role + `"}`))
	}
	return shim.Error("unexpected lookup")
}

func TestCertifiedReviewsRejectImpersonation(t *testing.T) {
	contract := &SmartContract{}
	stub := shimtest.NewMockStub("document_registry", nil)
	wrapper := &reviewStub{ChaincodeStubInterface: stub, role: "Workspace Manager"}
	ctx := &contractapi.TransactionContext{}
	ctx.SetStub(wrapper)
	ctx.SetClientIdentity(reviewIdentity{ou: "client", id: "manager"})
	if err := contract.EnableCertifiedReviews(ctx, "WS"); err == nil {
		t.Fatal("client should not be able to enable enforcement")
	}
	ctx.SetClientIdentity(reviewIdentity{ou: "admin"})
	stub.MockTransactionStart("enable")
	if err := contract.EnableCertifiedReviews(ctx, "WS"); err != nil {
		t.Fatal(err)
	}
	stub.MockTransactionEnd("enable")
	stub.MockTransactionStart("submit")
	if err := contract.RegisterDocument(ctx, "DOC", "hash", "cid", "WS", "1", "author"); err != nil {
		t.Fatal(err)
	}
	stub.MockTransactionEnd("submit")
	if err := contract.ValidateDocument(ctx, "DOC", "manager", "APPROVE", ""); err == nil {
		t.Fatal("legacy administrator signature should be rejected")
	}
	ctx.SetClientIdentity(reviewIdentity{ou: "client", id: "another"})
	if err := contract.ValidateDocument(ctx, "DOC", "manager", "APPROVE", ""); err == nil {
		t.Fatal("mismatched certificate should be rejected")
	}
	ctx.SetClientIdentity(reviewIdentity{ou: "client", id: "manager"})
	wrapper.role = "End User"
	if err := contract.ValidateDocument(ctx, "DOC", "manager", "APPROVE", ""); err == nil {
		t.Fatal("reviewer must have the manager role")
	}
	wrapper.role = "Workspace Manager"
	stub.MockTransactionStart("approve")
	if err := contract.ValidateDocument(ctx, "DOC", "manager", "APPROVE", ""); err != nil {
		t.Fatal(err)
	}
	stub.MockTransactionEnd("approve")
	doc, err := contract.GetDocument(ctx, "DOC")
	if err != nil || doc.ValidatorID != "manager" || doc.Status != "APPROVED" {
		t.Fatalf("unexpected result: %v %v", doc, err)
	}
}
