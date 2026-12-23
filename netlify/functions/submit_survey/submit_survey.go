package main

import (
	"alpha-auriga.com/website/netlify/functions/shared/gone"
	"github.com/aws/aws-lambda-go/lambda"
)

func main() { lambda.Start(gone.HandleRequest) }
