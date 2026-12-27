# needs the source of immudb 1.12.5 in ~/ib, its program in ~/bin, and client.go.txt here as client.go
cd ~; R=~/ib/github.com/codenotary/immudb@v1.12.5; mkdir -p $R/cmd/xclient; cp client.go $R/cmd/xclient/main.go; (cd $R && go build -o ~/bin/xclient ./cmd/xclient) || exit 1
d=$(mktemp -d); mkdir $d/state $d/state-new; s(){ (cd $d; exec ~/bin/immudb --dir $d/data --port 13322 --web-server=false --metrics-server=false --pgsql-server=false > $d/log 2>&1) & p=$!; sleep 3; }
s; ~/bin/xclient $d/state 13322 set; ~/bin/xclient $d/state 13322 get; pkill -9 -x immudb; wait 2>/dev/null
: > $d/data/immudb.identifier; echo "- the file emptied, as after the power cut"; s; tail -1 $d/log; pkill -9 -x immudb
rm $d/data/immudb.identifier; echo "- the empty file removed by hand"; s; ~/bin/xclient $d/state 13322 get; ~/bin/xclient $d/state-new 13322 get; pkill -9 -x immudb; ls $d/state
