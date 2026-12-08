package main

import (
	"context"
	"errors"
	"testing"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/firehose"
	"github.com/aws/aws-sdk-go-v2/service/firehose/types"
)

type stubBatchAPI struct {
	input *firehose.PutRecordBatchInput
	response *firehose.PutRecordBatchOutput
	err error
}

func (s *stubBatchAPI) PutRecordBatch(_ context.Context,input *firehose.PutRecordBatchInput,_ ...func(*firehose.Options))(*firehose.PutRecordBatchOutput,error) {
	s.input=input
	return s.response,s.err
}

func TestFirehoseBatchResponseContract(t *testing.T) {
	ok:=types.PutRecordBatchResponseEntry{RecordId:aws.String("accepted")}
	failed:=types.PutRecordBatchResponseEntry{ErrorCode:aws.String("ServiceUnavailableException")}
	items:=[]outboxDelivery{{payload:[]byte("one\n")},{payload:[]byte("two\n")}}
	cases:=[]struct{
		name string
		response *firehose.PutRecordBatchOutput
		err error
		valid bool
	}{
		{"mixed",&firehose.PutRecordBatchOutput{FailedPutCount:aws.Int32(1),RequestResponses:[]types.PutRecordBatchResponseEntry{ok,failed}},nil,true},
		{"transport",nil,errors.New("transport error"),false},
		{"nil",nil,nil,false},
		{"short",&firehose.PutRecordBatchOutput{FailedPutCount:aws.Int32(0),RequestResponses:[]types.PutRecordBatchResponseEntry{ok}},nil,false},
		{"wrong count",&firehose.PutRecordBatchOutput{FailedPutCount:aws.Int32(0),RequestResponses:[]types.PutRecordBatchResponseEntry{ok,failed}},nil,false},
		{"missing ID",&firehose.PutRecordBatchOutput{FailedPutCount:aws.Int32(0),RequestResponses:[]types.PutRecordBatchResponseEntry{ok,{}}},nil,false},
		{"missing count",&firehose.PutRecordBatchOutput{RequestResponses:[]types.PutRecordBatchResponseEntry{ok,ok}},nil,false},
	}
	for _,tc:=range cases {
		t.Run(tc.name,func(t *testing.T){
			client:=&stubBatchAPI{response:tc.response,err:tc.err}
			p:=&outboxBatchPublisher{client:client,streamName:"test-stream"}
			got,err:=p.publishBatch(context.Background(),items)
			if tc.valid {
				if err!=nil || len(got)!=2 || !got[0] || got[1] {t.Fatalf("mixed response: %v %v",got,err)}
				if *client.input.DeliveryStreamName!="test-stream" || string(client.input.Records[1].Data)!="two\n" {t.Fatal("batch payload changed")}
			} else if err==nil || got!=nil {t.Fatalf("ambiguous response accepted: %v %v",got,err)}
		})
	}
}

func TestFirehoseBatchLimits(t *testing.T) {
	client:=&stubBatchAPI{}
	p:=&outboxBatchPublisher{client:client,streamName:"test-stream"}
	large:=outboxDelivery{payload:make([]byte,maxFirehoseRecordBytes)}
	for _,items:=range [][]outboxDelivery{nil,make([]outboxDelivery,outboxBatchRecords+1),{{payload:nil}},{{payload:make([]byte,maxFirehoseRecordBytes+1)}},{large,large,large,large}} {
		if _,err:=p.publishBatch(context.Background(),items);err==nil {t.Fatal("invalid batch accepted")}
		if client.input!=nil {t.Fatal("invalid batch called Firehose")}
	}
}
