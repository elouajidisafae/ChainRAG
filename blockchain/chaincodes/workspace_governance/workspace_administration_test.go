package main

import (
	"crypto/x509"
	"crypto/x509/pkix"
	"testing"

	"github.com/hyperledger/fabric-chaincode-go/pkg/cid"
	"github.com/hyperledger/fabric-chaincode-go/shimtest"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

type workspaceIdentity struct {
	cid.ClientIdentity
	role string
}

func (workspaceIdentity) GetMSPID() (string, error) { return "Org1MSP", nil }

func (i workspaceIdentity) GetX509Certificate() (*x509.Certificate, error) {
	return &x509.Certificate{Subject: pkix.Name{OrganizationalUnit: []string{i.role}}}, nil
}

func TestAdminWorkspaceAssignments(t *testing.T) {
	cc := &SmartContract{}
	stub := shimtest.NewMockStub("workspace_governance", nil)
	ctx := &contractapi.TransactionContext{}
	ctx.SetStub(stub)
	run := func(id string, fn func() error) {
		t.Helper()
		stub.MockTransactionStart(id)
		defer stub.MockTransactionEnd(id)
		if err := fn(); err != nil {
			t.Fatal(err)
		}
	}
	run("create", func() error { return cc.CreateWorkspace(ctx, "WS", "Workspace", "manager") })
	ctx.SetClientIdentity(workspaceIdentity{role: "client"})
	if err := cc.SetWorkspaceAuditor(ctx, "WS", "auditor", true); err == nil {
		t.Fatal("non-admin could grant auditing")
	}
	ctx.SetClientIdentity(workspaceIdentity{role: "admin"})
	run("grant", func() error { return cc.SetWorkspaceAuditor(ctx, "WS", "auditor", true) })
	if err := cc.ReplaceWorkspaceManager(ctx, "WS", "auditor"); err == nil {
		t.Fatal("replaced a current auditor role")
	}
	run("remove", func() error { return cc.SetWorkspaceAuditor(ctx, "WS", "auditor", false) })
	run("replace", func() error { return cc.ReplaceWorkspaceManager(ctx, "WS", "next") })
	owner, err := cc.GetWorkspace(ctx, "WS")
	if err != nil || owner.OwnerID != "next" {
		t.Fatalf("owner: %v %v", owner, err)
	}
	for _, user := range []string{"manager", "auditor"} {
		member, err := cc.GetMember(ctx, "WS", user)
		if err != nil || member.Status != "REVOKED" {
			t.Fatalf("%s: %v %v", user, member, err)
		}
	}
}
