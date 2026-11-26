package main

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/hyperledger/fabric-chaincode-go/shimtest"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

func TestRegisterDocumentWithMerkle(t *testing.T) {
	chaincode, err := contractapi.NewChaincode(&SmartContract{})
	if err != nil {
		t.Fatal(err)
	}
	stub := shimtest.NewMockStub("document_registry", chaincode)
	invoke := func(tx string, values ...string) []byte {
		t.Helper()
		args := make([][]byte, len(values))
		for i, value := range values {
			args[i] = []byte(value)
		}
		result := stub.MockInvoke(tx, args)
		if result.Status != 200 {
			t.Fatalf("%s: %s", values[0], result.Message)
		}
		return result.Payload
	}

	root := strings.Repeat("a", 64)
	invoke("tx1", "RegisterDocumentWithMerkle", "DOC", "sha256", "cid", "WS", "1", "author", root, "chainrag-chunks-v1", "3")
	invoke("tx2", "ValidateDocument", "DOC", "manager", "APPROVE", "ok")
	var doc Document
	if err := json.Unmarshal(invoke("tx3", "GetDocument", "DOC"), &doc); err != nil {
		t.Fatal(err)
	}
	if doc.Status != "APPROVED" || doc.MerkleRoot != root || doc.MerkleFormat != "chainrag-chunks-v1" || doc.ChunkCount != 3 {
		t.Fatalf("manifeste ou statut inattendu : %+v", doc)
	}
}
