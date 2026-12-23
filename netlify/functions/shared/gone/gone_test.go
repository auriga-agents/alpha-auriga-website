package gone

import (
	"encoding/json"
	"testing"

	"github.com/aws/aws-lambda-go/events"
)

func TestAlwaysGone(t *testing.T) {
	for _, method := range []string{"GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE", "TRACE", "UNKNOWN", ""} {
		res, err := HandleRequest(events.APIGatewayProxyRequest{HTTPMethod: method, Body: "bad input"})
		var payload map[string]string
		if err != nil || res.StatusCode != 410 || res.Headers["Content-Type"] != "application/json; charset=utf-8" ||
			res.Headers["Cache-Control"] != "no-store" || json.Unmarshal([]byte(res.Body), &payload) != nil ||
			len(payload) != 1 || payload["message"] != "This service is closed while we rebuild it." {
			t.Errorf("unexpected response to %q", method)
		}
	}
}
