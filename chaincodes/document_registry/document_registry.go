package main

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"strconv"
	"time"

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
	return s.register(ctx, docID, sha256Hash, ipfsCID, workspaceID, version, authorID, "", "", 0)
}

func (s *SmartContract) RegisterDocumentWithMerkle(ctx contractapi.TransactionContextInterface, docID string, sha256Hash string, ipfsCID string, workspaceID string, version string, authorID string, root string, format string, count string) error {
	digest, hashErr := hex.DecodeString(root)
	chunkCount, countErr := strconv.ParseUint(count, 10, 53)
	if hashErr != nil || len(digest) != 32 || countErr != nil || chunkCount == 0 || format != "chainrag-chunks-v1" {
		return fmt.Errorf("manifeste Merkle invalide")
	}
	return s.register(ctx, docID, sha256Hash, ipfsCID, workspaceID, version, authorID, hex.EncodeToString(digest), format, chunkCount)
}

func (s *SmartContract) register(ctx contractapi.TransactionContextInterface, docID string, sha256Hash string, ipfsCID string, workspaceID string, version string, authorID string, root string, format string, count uint64) error {
	exists, err := s.DocumentExists(ctx, docID)
	if err != nil {
		return err
	}
	if exists {
		return fmt.Errorf("le document avec l'ID %s existe deja", docID)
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

	return ctx.GetStub().PutState(docID, docJSON)
}

func (s *SmartContract) ValidateDocument(ctx contractapi.TransactionContextInterface, docID string, validatorID string, decision string, comment string) error {
	doc, err := s.GetDocument(ctx, docID)
	if err != nil {
		return err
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

	return ctx.GetStub().PutState(docID, docJSON)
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
	iterator, err := ctx.GetStub().GetHistoryForKey(docID)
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

		txTime := time.Unix(response.Timestamp.Seconds, int64(response.Timestamp.Nanos)).UTC().Format(time.RFC3339)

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
	if err := chaincode.Start(); err != nil {
		fmt.Printf("Erreur demarrage chaincode: %s", err.Error())
	}
}
