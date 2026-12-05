package main

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/hyperledger/fabric-chaincode-go/shim"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

type SmartContract struct {
	contractapi.Contract
}

type Document struct {
	DocID               string `json:"doc_id"`
	WorkspaceID         string `json:"workspace_id"`
	Version             string `json:"version"`
	SHA256Hash          string `json:"sha256_hash"`
	IPFSCID             string `json:"ipfs_cid"`
	AuthorID            string `json:"author_id"`
	Status              string `json:"status"` // PENDING, APPROVED, REJECTED, REVOKED
	ValidatorID         string `json:"validator_id"`
	ValidationTimestamp string `json:"validation_timestamp"`
	ValidationComment   string `json:"validation_comment"`
	CreatedAt           string `json:"created_at"`
	MerkleRoot          string `json:"merkle_root"`
	MerkleFormat        string `json:"merkle_format"`
	ChunkCount          uint64 `json:"chunk_count"`
}

type HistoryQueryResult struct {
	TxId      string    `json:"tx_id"`
	Timestamp string    `json:"timestamp"`
	IsDelete  bool      `json:"is_delete"`
	Record    *Document `json:"record"`
}

func (s *SmartContract) RegisterDocument(ctx contractapi.TransactionContextInterface, docID string, sha256Hash string, ipfsCID string, workspaceID string, version string, authorID string) error {
	return s.register(ctx, docID, sha256Hash, ipfsCID, workspaceID, version, authorID, "", "", 0, docID)
}

func (s *SmartContract) RegisterDocumentWithMerkle(ctx contractapi.TransactionContextInterface, docID string, sha256Hash string, ipfsCID string, workspaceID string, version string, authorID string, root string, format string, count string) error {
	return s.registerWithManifest(ctx, docID, sha256Hash, ipfsCID, workspaceID, version, authorID, root, format, count, docID)
}

func (s *SmartContract) registerWithManifest(ctx contractapi.TransactionContextInterface, docID, sha256Hash, ipfsCID, workspaceID, version, authorID, root, format, count, key string) error {
	digest, hashErr := hex.DecodeString(root)
	chunkCount, countErr := strconv.ParseUint(count, 10, 53)
	if hashErr != nil || len(digest) != 32 || countErr != nil || chunkCount == 0 || format != "chainrag-chunks-v1" {
		return fmt.Errorf("manifeste Merkle invalide")
	}
	return s.register(ctx, docID, sha256Hash, ipfsCID, workspaceID, version, authorID, hex.EncodeToString(digest), format, chunkCount, key)
}

func (s *SmartContract) register(ctx contractapi.TransactionContextInterface, docID string, sha256Hash string, ipfsCID string, workspaceID string, version string, authorID string, root string, format string, count uint64, key string) error {
	existing, err := ctx.GetStub().GetState(key)
	if err != nil {
		return err
	}
	if existing != nil {
		return fmt.Errorf("le document %s ou sa version %s existe deja", docID, version)
	}

	txTimestamp, err := ctx.GetStub().GetTxTimestamp()
	if err != nil {
		return err
	}
	formattedTime := time.Unix(txTimestamp.Seconds, int64(txTimestamp.Nanos)).UTC().Format(time.RFC3339)

	doc := Document{
		DocID:               docID,
		WorkspaceID:         workspaceID,
		Version:             version,
		SHA256Hash:          sha256Hash,
		IPFSCID:             ipfsCID,
		AuthorID:            authorID,
		Status:              "PENDING",
		ValidatorID:         "",
		ValidationTimestamp: "",
		ValidationComment:   "",
		CreatedAt:           formattedTime,
		MerkleRoot:          root,
		MerkleFormat:        format,
		ChunkCount:          count,
	}

	docJSON, err := json.Marshal(doc)
	if err != nil {
		return err
	}

	return ctx.GetStub().PutState(key, docJSON)
}

func (s *SmartContract) StageDocumentVersion(ctx contractapi.TransactionContextInterface, docID, version, sha256Hash, ipfsCID, authorID, root, format, count string) error {
	active, err := s.GetDocument(ctx, docID)
	if err != nil {
		return err
	}
	if err := checkNewVersion(active, version); err != nil {
		return err
	}
	key, err := versionKey(ctx, docID, version)
	if err != nil {
		return err
	}
	return s.registerWithManifest(ctx, docID, sha256Hash, ipfsCID, active.WorkspaceID, version, authorID, root, format, count, key)
}

func (s *SmartContract) GetDocumentVersion(ctx contractapi.TransactionContextInterface, docID, version string) (*Document, error) {
	current, err := s.GetDocument(ctx, docID)
	if err != nil {
		return nil, err
	}
	if current.Version == version {
		return current, nil
	}
	key, err := versionKey(ctx, docID, version)
	if err != nil {
		return nil, err
	}
	data, err := ctx.GetStub().GetState(key)
	if err != nil {
		return nil, err
	}
	if data == nil {
		return nil, fmt.Errorf("version %s inexistante pour %s", version, docID)
	}
	var doc Document
	if err := json.Unmarshal(data, &doc); err != nil {
		return nil, err
	}
	return &doc, nil
}

type DocumentVersion struct {
	Document  Document `json:"document"`
	IsCurrent bool     `json:"is_current"`
}

func (s *SmartContract) ListDocumentVersions(ctx contractapi.TransactionContextInterface, docID string) ([]DocumentVersion, error) {
	current, err := s.GetDocument(ctx, docID)
	if err != nil {
		return nil, err
	}
	entries, err := ctx.GetStub().GetStateByPartialCompositeKey("documentVersion", []string{docID})
	if err != nil {
		return nil, err
	}
	defer entries.Close()

	versions := []DocumentVersion{{Document: *current, IsCurrent: true}}
	for entries.HasNext() {
		entry, err := entries.Next()
		if err != nil {
			return nil, err
		}
		var version Document
		if err := json.Unmarshal(entry.Value, &version); err != nil {
			return nil, err
		}
		if version.DocID == docID && version.WorkspaceID == current.WorkspaceID && version.Version != current.Version {
			versions = append(versions, DocumentVersion{Document: version})
		}
	}
	return versions, nil
}

func (s *SmartContract) ActivateDocumentVersion(ctx contractapi.TransactionContextInterface, docID, version, validatorID, comment string) error {
	active, err := s.GetDocument(ctx, docID)
	if err != nil {
		return err
	}
	if err := checkNewVersion(active, version); err != nil {
		return err
	}
	pending, err := s.GetDocumentVersion(ctx, docID, version)
	if err != nil {
		return err
	}
	if pending.Status != "PENDING" {
		return fmt.Errorf("la version %s doit etre PENDING", version)
	}
	if err := requireReviewIdentity(ctx, pending.WorkspaceID, validatorID); err != nil {
		return err
	}
	if pending.AuthorID == "" || validatorID == "" || pending.AuthorID == validatorID {
		return fmt.Errorf("le validateur doit etre different de l'auteur de la version")
	}
	oldKey, err := versionKey(ctx, docID, active.Version)
	if err != nil {
		return err
	}
	newKey, err := versionKey(ctx, docID, version)
	if err != nil {
		return err
	}
	timestamp, err := ctx.GetStub().GetTxTimestamp()
	if err != nil {
		return err
	}
	if active.Status == "APPROVED" {
		active.Status = "SUPERSEDED"
	}
	pending.Status = "APPROVED"
	pending.ValidatorID = validatorID
	pending.ValidationComment = comment
	pending.ValidationTimestamp = time.Unix(timestamp.Seconds, int64(timestamp.Nanos)).UTC().Format(time.RFC3339)
	archived, err := json.Marshal(active)
	if err != nil {
		return err
	}
	activated, err := json.Marshal(pending)
	if err != nil {
		return err
	}
	if err := ctx.GetStub().PutState(oldKey, archived); err != nil {
		return err
	}
	if err := ctx.GetStub().DelState(newKey); err != nil {
		return err
	}
	return ctx.GetStub().PutState(docID, activated)
}

func (s *SmartContract) RejectDocumentVersion(ctx contractapi.TransactionContextInterface, docID, version, validatorID, comment string) error {
	current, err := s.GetDocument(ctx, docID)
	if err != nil {
		return err
	}
	if current.Version == version {
		return fmt.Errorf("la version courante ne peut pas etre rejetee via cette transaction")
	}
	pending, err := s.GetDocumentVersion(ctx, docID, version)
	if err != nil {
		return err
	}
	if pending.Status != "PENDING" {
		return fmt.Errorf("la version %s doit etre PENDING", version)
	}
	if err := requireReviewIdentity(ctx, pending.WorkspaceID, validatorID); err != nil {
		return err
	}
	if pending.AuthorID == "" || validatorID == "" || pending.AuthorID == validatorID {
		return fmt.Errorf("le validateur doit etre different de l'auteur de la version")
	}
	comment = strings.TrimSpace(comment)
	if comment == "" {
		return fmt.Errorf("un motif de rejet est requis")
	}
	timestamp, err := ctx.GetStub().GetTxTimestamp()
	if err != nil {
		return err
	}
	pending.Status = "REJECTED"
	pending.ValidatorID = validatorID
	pending.ValidationComment = comment
	pending.ValidationTimestamp = time.Unix(timestamp.Seconds, int64(timestamp.Nanos)).UTC().Format(time.RFC3339)
	data, err := json.Marshal(pending)
	if err != nil {
		return err
	}
	key, err := versionKey(ctx, docID, version)
	if err != nil {
		return err
	}
	return ctx.GetStub().PutState(key, data)
}

func versionKey(ctx contractapi.TransactionContextInterface, docID, version string) (string, error) {
	return ctx.GetStub().CreateCompositeKey("documentVersion", []string{docID, version})
}

func checkNewVersion(active *Document, version string) error {
	current, currentErr := strconv.ParseUint(active.Version, 10, 53)
	next, nextErr := strconv.ParseUint(version, 10, 53)
	if (active.Status != "APPROVED" && active.Status != "REVOKED") || active.MerkleRoot == "" || currentErr != nil || nextErr != nil ||
		strconv.FormatUint(next, 10) != version || next <= current {
		return fmt.Errorf("la nouvelle version doit etre superieure a une version approuvee ou revoquee avec manifeste Merkle")
	}
	return nil
}

func (s *SmartContract) ListWorkspaceDocuments(ctx contractapi.TransactionContextInterface, workspaceID string) ([]Document, error) {
	entries, err := ctx.GetStub().GetStateByRange("", "")
	if err != nil {
		return nil, err
	}
	defer entries.Close()

	documents := make([]Document, 0)
	for entries.HasNext() {
		entry, err := entries.Next()
		if err != nil {
			return nil, err
		}
		var doc Document
		if err := json.Unmarshal(entry.Value, &doc); err != nil {
			return nil, err
		}
		if doc.DocID == entry.Key && doc.WorkspaceID == workspaceID {
			documents = append(documents, doc)
		}
	}
	return documents, nil
}

func (s *SmartContract) ValidateDocument(ctx contractapi.TransactionContextInterface, docID string, validatorID string, decision string, comment string) error {
	doc, err := s.GetDocument(ctx, docID)
	if err != nil {
		return err
	}

	if doc.Status != "PENDING" {
		return fmt.Errorf("le document doit etre PENDING pour etre valide ou rejete")
	}

	if err := requireReviewIdentity(ctx, doc.WorkspaceID, validatorID); err != nil {
		return err
	}
	if doc.AuthorID == "" || validatorID == "" || doc.AuthorID == validatorID {
		return fmt.Errorf("le validateur doit etre different de l'auteur de la version")
	}

	txTimestamp, err := ctx.GetStub().GetTxTimestamp()
	if err != nil {
		return err
	}
	formattedTime := time.Unix(txTimestamp.Seconds, int64(txTimestamp.Nanos)).UTC().Format(time.RFC3339)

	if decision == "APPROVE" {
		doc.Status = "APPROVED"
	} else if decision == "REJECT" {
		doc.Status = "REJECTED"
	} else {
		return fmt.Errorf("decision non valide: utilisez APPROVE ou REJECT")
	}

	doc.ValidatorID = validatorID
	doc.ValidationTimestamp = formattedTime
	doc.ValidationComment = comment

	docJSON, err := json.Marshal(doc)
	if err != nil {
		return err
	}

	return ctx.GetStub().PutState(docID, docJSON)
}

func (s *SmartContract) RevokeDocument(ctx contractapi.TransactionContextInterface, docID string, revokerID string, reason string) error {
	doc, err := s.GetDocument(ctx, docID)
	if err != nil {
		return err
	}

	return s.revoke(ctx, doc, revokerID, reason)
}

func (s *SmartContract) RevokeActiveDocumentVersion(ctx contractapi.TransactionContextInterface, docID, version, revokerID, reason string) error {
	doc, err := s.GetDocument(ctx, docID)
	if err != nil {
		return err
	}
	if doc.Version != version || doc.Status != "APPROVED" {
		return fmt.Errorf("la version approuvee courante a change")
	}
	reason = strings.TrimSpace(reason)
	if reason == "" {
		return fmt.Errorf("un motif de revocation est requis")
	}
	return s.revoke(ctx, doc, revokerID, reason)
}

func (s *SmartContract) revoke(ctx contractapi.TransactionContextInterface, doc *Document, revokerID, reason string) error {

	txTimestamp, err := ctx.GetStub().GetTxTimestamp()
	if err != nil {
		return err
	}
	formattedTime := time.Unix(txTimestamp.Seconds, int64(txTimestamp.Nanos)).UTC().Format(time.RFC3339)

	doc.Status = "REVOKED"
	doc.ValidatorID = revokerID
	doc.ValidationTimestamp = formattedTime
	doc.ValidationComment = fmt.Sprintf("REVOKED: %s", reason)

	docJSON, err := json.Marshal(doc)
	if err != nil {
		return err
	}

	return ctx.GetStub().PutState(doc.DocID, docJSON)
}

func (s *SmartContract) GetDocument(ctx contractapi.TransactionContextInterface, docID string) (*Document, error) {
	docJSON, err := ctx.GetStub().GetState(docID)
	if err != nil {
		return nil, fmt.Errorf("erreur de lecture du ledger: %v", err)
	}
	if docJSON == nil {
		return nil, fmt.Errorf("le document %s n'existe pas", docID)
	}

	var doc Document
	if err := json.Unmarshal(docJSON, &doc); err != nil {
		return nil, err
	}

	return &doc, nil
}

func (s *SmartContract) VerifyIntegrity(ctx contractapi.TransactionContextInterface, docID string, targetSHA256 string) (bool, error) {
	doc, err := s.GetDocument(ctx, docID)
	if err != nil {
		return false, err
	}
	return (doc.SHA256Hash == targetSHA256 && doc.Status == "APPROVED"), nil
}

func (s *SmartContract) GetDocumentHistory(ctx contractapi.TransactionContextInterface, docID string) ([]HistoryQueryResult, error) {
	return readDocumentHistory(ctx, docID)
}

func (s *SmartContract) GetDocumentVersionHistory(ctx contractapi.TransactionContextInterface, docID, version string) ([]HistoryQueryResult, error) {
	if _, err := s.GetDocumentVersion(ctx, docID, version); err != nil {
		return nil, err
	}
	key, err := versionKey(ctx, docID, version)
	if err != nil {
		return nil, err
	}
	return readDocumentHistory(ctx, key)
}

func readDocumentHistory(ctx contractapi.TransactionContextInterface, key string) ([]HistoryQueryResult, error) {
	iterator, err := ctx.GetStub().GetHistoryForKey(key)
	if err != nil {
		return nil, err
	}
	defer iterator.Close()

	var records []HistoryQueryResult
	for iterator.HasNext() {
		response, err := iterator.Next()
		if err != nil {
			return nil, err
		}

		var doc Document
		if len(response.Value) > 0 {
			if err := json.Unmarshal(response.Value, &doc); err != nil {
				return nil, err
			}
		}

		txTime := time.Unix(response.Timestamp.Seconds, int64(response.Timestamp.Nanos)).UTC().Format(time.RFC3339Nano)

		records = append(records, HistoryQueryResult{
			TxId:      response.TxId,
			Timestamp: txTime,
			IsDelete:  response.IsDelete,
			Record:    &doc,
		})
	}

	return records, nil
}

func (s *SmartContract) DocumentExists(ctx contractapi.TransactionContextInterface, docID string) (bool, error) {
	docJSON, err := ctx.GetStub().GetState(docID)
	if err != nil {
		return false, err
	}
	return docJSON != nil, nil
}

func main() {
	chaincode, err := contractapi.NewChaincode(&SmartContract{})
	if err != nil {
		fmt.Printf("Erreur creation chaincode DocumentRegistry: %s", err.Error())
		return
	}
	start := chaincode.Start
	if address := os.Getenv("CHAINRAG_CHAINCODE_ADDRESS"); address != "" {
		server := &shim.ChaincodeServer{
			CCID: os.Getenv("CHAINRAG_CHAINCODE_ID"), Address: address,
			CC: chaincode, TLSProps: shim.TLSProperties{Disabled: true},
		}
		start = server.Start
	}
	if err := start(); err != nil {
		fmt.Printf("Erreur demarrage chaincode: %s", err.Error())
	}
}
