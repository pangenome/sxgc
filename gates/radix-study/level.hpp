// Level-order ping-pong. A frontier contains disjoint >24-record parents only;
// finish tiny children immediately in A. Contiguous blocks per worker avoid
// sorting the next frontier by offset and bound simultaneously active streams.
struct Interval {U lo,hi;bool in_a;};
void level_sort(Occ* a,Occ* b,const DigitCounts& roots,U workers,unsigned width,bool top){
    std::vector<Interval> level;for(int d=0;d<256;++d){U lo=d?roots[d-1]:0;if(roots[d]>lo)level.push_back({lo,roots[d],true});}
    for(unsigned d=1;d<16 && !level.empty();d+=width){unsigned k=std::min<unsigned>(width,16-d);
        unsigned bins=1u<<(8*k);std::vector<U> prefix(1,0),bounds(workers+1);
        for(auto r:level)prefix.push_back(prefix.back()+r.hi-r.lo);
        for(U t=0;t<=workers;++t)bounds[t]=std::lower_bound(prefix.begin(),prefix.end(),prefix.back()*t/workers)-prefix.begin();
        std::vector<std::vector<Interval>> children(workers);
        #pragma omp parallel for num_threads(workers) schedule(static,1)
        for(U t=0;t<workers;++t){std::vector<U> count(bins),next(bins);std::vector<unsigned> seen;
            auto key=[&](const Occ& x){auto v=digit(x,d);return k==2?v*256+digit(x,d+1):v;};
            auto finish=[&](Occ* p,U lo,U hi,bool already_equal){if(!already_equal && hi-lo>1)std::sort(p+lo,p+hi,Prefix::before);
                if(p!=a)std::copy(p+lo,p+hi,a+lo);};
            for(U i=bounds[t];i<bounds[t+1];++i){auto [lo,hi,in_a]=level[i];Occ* src=in_a?a:b;Occ* dst=in_a?b:a;
                if(!top && hi-lo<=24){finish(src,lo,hi,false);continue;}
                Occ first=src[lo];U diff=0;seen.clear();
                for(U z=lo;z<hi;++z){const Occ& x=src[z];unsigned v=key(x);if(!count[v]++)seen.push_back(v);diff|=(x.k1^first.k1)|(x.k2^first.k2);}
                if(seen.size()==1){count[seen[0]]=0;if(top){std::copy(src+lo,src+hi,dst+lo);continue;}if(!diff)finish(src,lo,hi,true);else children[t].push_back(level[i]);continue;}
                std::sort(seen.begin(),seen.end());U at=lo;
                for(auto v:seen){next[v]=at;at+=count[v];count[v]=0;}
                for(U z=lo;z<hi;++z){auto x=src[z];dst[next[key(x)]++]=x;}
                if(top)continue;at=lo;for(auto v:seen){U end=next[v];if(end-at<=24 || d+k==16)finish(dst,at,end,d+k==16);
                    else children[t].push_back({at,end,!in_a});at=end;}
            }
        }
        level.clear();for(auto& c:children)level.insert(level.end(),c.begin(),c.end());
    }
}
