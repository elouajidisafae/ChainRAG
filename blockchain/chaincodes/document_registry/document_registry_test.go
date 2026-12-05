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
	selfReview := stub.MockInvoke("self-v1", [][]byte{
		[]byte("ValidateDocument"), []byte("DOC"), []byte("author"), []byte("APPROVE"), []byte("self"),
	})
	if selfReview.Status == 200 {
		t.Fatal("auteur autorisé à approuver sa propre version")
	}
	invoke("tx2", "ValidateDocument", "DOC", "manager", "APPROVE", "ok")
	var doc Document
	if err := json.Unmarshal(invoke("tx3", "GetDocument", "DOC"), &doc); err != nil {
		t.Fatal(err)
	}
	if doc.Status != "APPROVED" || doc.MerkleRoot != root || doc.MerkleFormat != "chainrag-chunks-v1" || doc.ChunkCount != 3 {
		t.Fatalf("manifeste ou statut inattendu : %+v", doc)
	}

	invoke("tx4", "StageDocumentVersion", "DOC", "2", "sha256-v2", "cid-v2", "author", root, "chainrag-chunks-v1", "3")
	read := func(tx string, args ...string) Document {
		t.Helper()
		var record Document
		if err := json.Unmarshal(invoke(tx, args...), &record); err != nil {
			t.Fatal(err)
		}
		return record
	}
	if current := read("tx5", "GetDocument", "DOC"); current.Version != "1" || current.Status != "APPROVED" {
		t.Fatalf("version active avant bascule : %+v", current)
	}
	if pending := read("tx6", "GetDocumentVersion", "DOC", "2"); pending.Status != "PENDING" {
		t.Fatalf("nouvelle version avant bascule : %+v", pending)
	}
	var versions []DocumentVersion
	if err := json.Unmarshal(invoke("before-switch", "ListDocumentVersions", "DOC"), &versions); err != nil {
		t.Fatal(err)
	}
	if len(versions) != 2 || !versions[0].IsCurrent || versions[0].Document.Version != "1" ||
		versions[1].IsCurrent || versions[1].Document.Status != "PENDING" {
		t.Fatalf("versions avant bascule : %+v", versions)
	}

	selfActivation := stub.MockInvoke("self-v2", [][]byte{
		[]byte("ActivateDocumentVersion"), []byte("DOC"), []byte("2"), []byte("author"), []byte("self"),
	})
	if selfActivation.Status == 200 {
		t.Fatal("auteur autorisé à activer sa propre version")
	}
	invoke("tx7", "ActivateDocumentVersion", "DOC", "2", "manager", "ok")
	if current := read("tx8", "GetDocument", "DOC"); current.Version != "2" || current.Status != "APPROVED" || current.IPFSCID != "cid-v2" {
		t.Fatalf("version active après bascule : %+v", current)
	}
	if old := read("tx9", "GetDocumentVersion", "DOC", "1"); old.Status != "SUPERSEDED" || old.IPFSCID != "cid" {
		t.Fatalf("ancienne version après bascule : %+v", old)
	}

	if err := json.Unmarshal(invoke("after-switch", "ListDocumentVersions", "DOC"), &versions); err != nil {
		t.Fatal(err)
	}
	if len(versions) != 2 || versions[0].Document.Version != "2" || !versions[0].IsCurrent ||
		versions[1].Document.Status != "SUPERSEDED" || versions[1].IsCurrent {
		t.Fatalf("versions après bascule : %+v", versions)
	}

	invoke("tx10", "RegisterDocument", "OTHER", "sha256", "cid", "OTHER_WS", "1", "author")
	invoke("tx11", "RegisterDocument", "PENDING_DOC", "sha256", "cid", "WS", "1", "author")
	invoke("tx12", "ValidateDocument", "PENDING_DOC", "manager", "REJECT", "reason")
	var documents []Document
	if err := json.Unmarshal(invoke("tx13", "ListWorkspaceDocuments", "WS"), &documents); err != nil {
		t.Fatal(err)
	}
	if len(documents) != 2 || documents[0].DocID != "DOC" || documents[0].Version != "2" ||
		documents[1].DocID != "PENDING_DOC" || documents[1].Status != "REJECTED" {
		t.Fatalf("liste inattendue : %+v", documents)
	}
	rejected := stub.MockInvoke("tx14", [][]byte{
		[]byte("ValidateDocument"), []byte("PENDING_DOC"), []byte("manager"), []byte("APPROVE"), []byte("retry"),
	})
	if rejected.Status == 200 {
		t.Fatal("une version rejetée doit refuser une approbation directe")
	}

	invoke("tx15", "StageDocumentVersion", "DOC", "3", "sha256-v3", "cid-v3", "author", root, "chainrag-chunks-v1", "3")
	invoke("tx16", "RejectDocumentVersion", "DOC", "3", "manager", "incorrect text")
	if current := read("tx17", "GetDocument", "DOC"); current.Status != "APPROVED" || current.Version != "2" {
		t.Fatalf("le rejet a modifié la version active : %+v", current)
	}
	if rejected := read("tx18", "GetDocumentVersion", "DOC", "3"); rejected.Status != "REJECTED" || rejected.ValidationComment != "incorrect text" {
		t.Fatalf("rejet absent de l'historique : %+v", rejected)
	}
	invoke("tx19", "StageDocumentVersion", "DOC", "4", "sha256-v4", "cid-v4", "author", root, "chainrag-chunks-v1", "3")

	stale := stub.MockInvoke("stale-revoke", [][]byte{
		[]byte("RevokeActiveDocumentVersion"), []byte("DOC"), []byte("1"), []byte("manager"), []byte("old"),
	})
	if stale.Status == 200 {
		t.Fatal("une demande pour la version 1 a revoque la version 2")
	}
	if current := read("verify-active", "GetDocument", "DOC"); current.Status != "APPROVED" {
		t.Fatalf("la version 2 doit rester active apres la requete obsolete : %+v", current)
	}
	invoke("revoke-v2", "RevokeActiveDocumentVersion", "DOC", "2", "manager", "expired")
	if current := read("verify-revoked", "GetDocument", "DOC"); current.Status != "REVOKED" || current.Version != "2" || current.ValidationComment != "REVOKED: expired" {
		t.Fatalf("revocation inattendue : %+v", current)
	}
	invoke("replacement-stage", "StageDocumentVersion", "DOC", "5", "sha256-v5", "cid-v5", "author", root, "chainrag-chunks-v1", "3")
	if current := read("replacement-before-approval", "GetDocument", "DOC"); current.Version != "2" || current.Status != "REVOKED" {
		t.Fatalf("staging a replacement must preserve revocation: %+v", current)
	}
	if pending := read("replacement-pending", "GetDocumentVersion", "DOC", "5"); pending.Status != "PENDING" {
		t.Fatalf("replacement must await review: %+v", pending)
	}
	invoke("replacement-activate", "ActivateDocumentVersion", "DOC", "5", "manager", "replacement approved")
	if current := read("replacement-approved", "GetDocument", "DOC"); current.Version != "5" || current.Status != "APPROVED" {
		t.Fatalf("replacement was not activated: %+v", current)
	}
	if previous := read("replacement-archive", "GetDocumentVersion", "DOC", "2"); previous.Status != "REVOKED" || previous.ValidationComment != "REVOKED: expired" {
		t.Fatalf("activating a replacement must preserve revocation evidence: %+v", previous)
	}

}
