// Package gone retires the three interactive endpoints without loading the old backend.
package gone

import (
	"net/http"

	"github.com/aws/aws-lambda-go/events"
)

// HandleRequest ignores all input, including preflight requests and malformed bodies.
func HandleRequest(_ events.APIGatewayProxyRequest) (events.APIGatewayProxyResponse, error) {
	return events.APIGatewayProxyResponse{
		StatusCode: http.StatusGone,
		Headers:    map[string]string{"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"},
		Body:       "{\"message\":\"This service is closed while we rebuild it.\"}",
	}, nil
}
