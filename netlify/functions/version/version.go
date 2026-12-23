package main

import (
	"net/http"

	"github.com/IngoGiebel/project-genesis-asi/netlify/functions/shared"
	"github.com/aws/aws-lambda-go/events"
	"github.com/aws/aws-lambda-go/lambda"
)

func HandleRequest(req events.APIGatewayProxyRequest) (events.APIGatewayProxyResponse, error) {
	if req.HTTPMethod != http.MethodGet {
		return shared.JSONError(http.StatusMethodNotAllowed, "GET only"), nil
	}
	return shared.JSONSuccess(map[string]string{"version": shared.Version})
}

func main() { lambda.Start(HandleRequest) }
