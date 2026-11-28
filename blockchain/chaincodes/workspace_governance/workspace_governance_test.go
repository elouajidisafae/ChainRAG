package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"math/big"

	"encoding/json"
	"fmt"
	"github.com/golang/protobuf/proto"
	"github.com/hyperledger/fabric-protos-go/msp"
	"reflect"
	"testing"

	"github.com/hyperledger/fabric-chaincode-go/shimtest"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

func TestListUserWorkspaces(t *testing.T) {
	chaincode, err := contractapi.NewChaincode(&SmartContract{})
	if err != nil {
		t.Fatal(err)
	}
	stub := shimtest.NewMockStub("workspace_governance", chaincode)
	publicKey, privateKey, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	template := &x509.Certificate{SerialNumber: big.NewInt(1), Subject: pkix.Name{OrganizationalUnit: []string{"admin"}}}
	der, err := x509.CreateCertificate(rand.Reader, template, template, publicKey, privateKey)
	if err != nil {
		t.Fatal(err)
	}
	stub.Creator, err = proto.Marshal(&msp.SerializedIdentity{
		Mspid: "Org1MSP", IdBytes: pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}),
	})
	if err != nil {
		t.Fatal(err)
	}
	tx := 0
	invoke := func(values ...string) []byte {
		t.Helper()
		tx++
		args := make([][]byte, len(values))
		for i, value := range values {
			args[i] = []byte(value)
		}
		result := stub.MockInvoke(fmt.Sprint(tx), args)
		if result.Status != 200 {
			t.Fatalf("%s: %s", values[0], result.Message)
		}
		return result.Payload
	}

	invoke("CreateWorkspace", "FIN", "Finance", "alice")
	invoke("CreateWorkspace", "HR", "Human Resources", "bob")
	invoke("CreateWorkspace", "OPS", "Operations", "bob")
	invoke("AddMember", "HR", "alice", "End User")
	invoke("AddMember", "OPS", "alice", "End User")
	invoke("RevokeMember", "OPS", "alice")
	invoke("AddMember", "MISSING", "alice", "End User")

	var inventory []Workspace
	if err := json.Unmarshal(invoke("ListWorkspaces"), &inventory); err != nil {
		t.Fatal(err)
	}
	if len(inventory) != 3 || inventory[0].WorkspaceID != "FIN" || inventory[0].OwnerID != "alice" || !inventory[0].IsActive {
		t.Fatalf("inventaire global inattendu : %+v", inventory)
	}

	want := []WorkspaceAccess{
		{WorkspaceID: "FIN", Name: "Finance", Role: "Workspace Manager"},
		{WorkspaceID: "HR", Name: "Human Resources", Role: "End User"},
	}
	var got []WorkspaceAccess
	if err := json.Unmarshal(invoke("ListUserWorkspaces", "alice"), &got); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("workspaces: got %+v, want %+v", got, want)
	}
	if empty := string(invoke("ListUserWorkspaces", "outsider")); empty != "[]" {
		t.Fatalf("expected no workspaces, got %s", empty)
	}

	invoke("SetManagedMember", "HR", "bob", "reviewer", "Document Manager")
	for _, args := range [][][]byte{
		{[]byte("SetManagedMember"), []byte("HR"), []byte("alice"), []byte("reviewer"), []byte("End User")},
		{[]byte("RemoveManagedMember"), []byte("HR"), []byte("bob"), []byte("bob")},
	} {
		tx++
		if result := stub.MockInvoke(fmt.Sprint(tx), args); result.Status == 200 {
			t.Fatal("une modification de role non autorisee a reussi")
		}
	}
	invoke("RemoveManagedMember", "HR", "bob", "reviewer")
	var members WorkspaceMembers
	if err := json.Unmarshal(invoke("ListWorkspaceMembers", "HR"), &members); err != nil {
		t.Fatal(err)
	}
	if members.OwnerID != "bob" || len(members.Members) != 3 ||
		members.Members[2].UserID != "reviewer" || members.Members[2].Status != "REVOKED" {
		t.Fatalf("membres inattendus : %+v", members)
	}
}
