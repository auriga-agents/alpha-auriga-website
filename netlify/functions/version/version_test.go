package main

import (
	"encoding/json"
	"testing"

	"github.com/IngoGiebel/project-genesis-asi/netlify/functions/shared"
	"github.com/aws/aws-lambda-go/events"
)

func TestVersion(t *testing.T) {
	res, err := HandleRequest(events.APIGatewayProxyRequest{HTTPMethod: "GET"})
	var info map[string]string
	if err != nil || res.StatusCode != 200 || json.Unmarshal([]byte(res.Body), &info) != nil || info["version"] == "" || info["version"] != shared.BuildServerMeta()["version"] {
		t.Fatalf("unexpected version response: %+v, %v", res, err)
	}
	res, err = HandleRequest(events.APIGatewayProxyRequest{HTTPMethod: "POST"})
	if err != nil || res.StatusCode != 405 {
		t.Fatal("expected GET only")
	}
}
