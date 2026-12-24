package main

import (
	"maps"
	"testing"

	"google.golang.org/protobuf/encoding/protowire"
)

func network(id, name string) []byte {
	b := protowire.AppendString(protowire.AppendTag(nil, 1, protowire.BytesType), id)
	b = protowire.AppendString(protowire.AppendTag(b, 2, protowire.BytesType), name)
	return protowire.AppendVarint(protowire.AppendTag(b, 9, protowire.VarintType), 7) // a field this does not know
}

func TestNetworks(t *testing.T) {
	var answer []byte
	for _, n := range [][2]string{{"net_1", "w0-0000001"}, {"net_2", mark + "17"}, {"net_3", "w0-0000002"}, {"net_4", "w0-0000002"}} {
		answer = protowire.AppendBytes(protowire.AppendTag(answer, 1, protowire.BytesType), network(n[0], n[1]))
	}
	got, err := networks(answer)
	if err != nil || !maps.Equal(got, map[string]int{"w0-0000001": 1, "w0-0000002": 2}) {
		t.Fatalf("got %v, %v", got, err)
	}
	if _, err := networks(answer[:len(answer)-3]); err == nil {
		t.Fatal("an answer cut short was read as if it were whole")
	}
}
