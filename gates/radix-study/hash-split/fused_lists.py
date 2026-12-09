"""Generate the output-matched control in private scratch; only extend final emit."""
import hashlib, sys
from pathlib import Path
p=Path('xsa/runtime/pfp/parse.cpp'); data=p.read_bytes()
assert hashlib.sha256(data).hexdigest()=='8c52d5cf85e93f1032cdcc164162791fdd9e4254e04bb1342dbba7ebb33d25db'
s=data.decode()
def change(a,b):
    global s
    assert s.count(a)==1
    s=s.replace(a,b)
change('scratch.take(k*sizeof(Phrase));','''scratch.take(k*sizeof(Phrase));
    File list(dir/"lists",true);std::vector<double> writer_seconds(parts);''')
change('Writer<Phrase> refs{dict,{}};', '''// 512 KiB per active shard; only time buffered flushes, not individual inserts.
        std::array<U,65536> buffer;U used=0,offset=8*cuts[h];double write_s=0;
        auto flush_positions=[&](){if(!used)return;double start=omp_get_wtime();list.write(offset,buffer.data(),8*used);
            write_s+=omp_get_wtime()-start;offset+=8*used;used=0;};
        Writer<Phrase> refs{dict,{}};''')
change('for(;i<end;++i)tape[records[i].ordinal]=id;', '''for(;i<end;++i){tape[records[i].ordinal]=id;buffer[used++]=records[i].pos;
                if(used==buffer.size())flush_positions();}''')
change('refs.flush();check(id==bases[h+1]', '''flush_positions();writer_seconds[h]=write_s;refs.flush();check(id==bases[h+1]''')
change('double name_s=omp_get_wtime()-t;', '''double name_s=omp_get_wtime()-t;
    double worker_s=0;for(double v:writer_seconds)worker_s+=v;
    std::fprintf(stderr,"BUFFERED_POSITIONS bytes=%lu buffer_per_shard=%zu flush_worker_s=%.6f max_shard_flush_s=%.6f\\n",
        list.size(),65536*sizeof(U),worker_s,*std::max_element(writer_seconds.begin(),writer_seconds.end()));''')
Path(sys.argv[1]).write_text(s)
