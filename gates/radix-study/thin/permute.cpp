#include "common.hpp"

// Ordinals form a permutation. Each text shard therefore receives a known number
// of requests; appending in sorted-rank order is stable without storing ranks.
constexpr U shard_rows=1<<19, block_bytes=1<<15;
int main(int argc,char** argv){
    check_study_affinity();check(argc==4 && Mode(argv[3])=="cold","permute DIR permute|permute-a cold");
    Mode mode=argv[2];bool variant_a=mode=="permute-a";check(variant_a || mode=="permute","unknown permutation");
    fs::path dir=argv[1];DigitCounts roots;File(dir/"roots").read(0,&roots,sizeof roots);U n=roots.back();
    Table<Thin24> rows(dir/(variant_a?"decorated":"thin24"),n,false);Table<Payload> meta(dir/"payload",n,false),out(dir/(variant_a?"routed-a":"routed"),n,false,true);
    File req(dir/"requests",true),ans(dir/"answers",true);
    check(!posix_fallocate(req.fd,0,8*n)&&!posix_fallocate(ans.fd,0,16*n),"temp space");
    U shards=ceildiv(n,shard_rows);printf("records=%lu shards=%lu shard_rows=%lu buffer_bytes=%lu\n",n,shards,shard_rows,block_bytes);
    rows.residency("sorted24");meta.residency("payload");out.residency("out");auto s=begin();
    {
        std::vector<std::array<U,block_bytes/8>> buf(shards);std::vector<U> used(shards),at(shards);
        auto flush=[&](U sh){req.write(8*(sh*shard_rows+at[sh]),buf[sh].data(),8*used[sh]);at[sh]+=used[sh];used[sh]=0;};
        for(U i=0;i<n;++i){U idx=rows.p[i].idx,sh=idx/shard_rows;buf[sh][used[sh]++]=idx;if(used[sh]==buf[sh].size())flush(sh);}
        for(U sh=0;sh<shards;++sh){flush(sh);check(at[sh]==std::min(shard_rows,n-sh*shard_rows),"request coverage");}
    }
    double routed=omp_get_wtime()-s.t;
    {
        std::vector<U> idx(block_bytes/8);std::vector<Payload> tile(shard_rows),reply(idx.size());
        for(U lo=0;lo<n;lo+=shard_rows){U len=std::min(shard_rows,n-lo);std::copy_n(meta.p+lo,len,tile.data());
            for(U at=0;at<len;at+=idx.size()){U cnt=std::min<U>(idx.size(),len-at);req.read(8*(lo+at),idx.data(),8*cnt);
                for(U k=0;k<cnt;++k)reply[k]=tile[idx[k]-lo];ans.write(16*(lo+at),reply.data(),16*cnt);}}
    }
    double filled=omp_get_wtime()-s.t;fs::remove(dir/"requests");req.close();
    {
        std::vector<std::array<Payload,block_bytes/16>> buf(shards);std::vector<U> at(shards);
        for(U i=0;i<n;++i){U sh=rows.p[i].idx/shard_rows,slot=at[sh]%buf[sh].size();if(!slot){U lo=sh*shard_rows+at[sh];
                U cnt=std::min<U>(buf[sh].size(),n-lo);ans.read(16*lo,buf[sh].data(),16*cnt);}
            out.p[i]=buf[sh][slot];++at[sh];}
    }
    fs::remove(dir/"answers");ans.close();double kernel=omp_get_wtime()-s.t;out.sync_cold();finish(mode,s,kernel);
    printf("route_seconds=%.6f fill_seconds=%.6f restore_seconds=%.6f\n",routed,filled-routed,kernel-filled);
    std::unique_ptr<Table<Thin24>> ref;if(variant_a)ref=std::make_unique<Table<Thin24>>(dir/"thin24",n,false);
    Finger f;for(U i=0;i<n;++i){auto r=rows.p[i];if(ref)r.k2=ref->p[i].k2;f.add(row_hash(out.p[i],r));}f.print("fingerprint");
}
