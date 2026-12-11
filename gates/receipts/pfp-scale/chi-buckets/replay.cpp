// Qualification only. Compile with the row library's own native build includes.
#define XSA_ROW_LIBRARY
#include "xsa_finish.cpp"
int main(int argc,char** argv) {
    pf_check(argc==4,"replay RUN_DUMP PREFIX EXPECTED_M5");
    const std::string prefix=argv[2];
    int fd=::open(argv[1],O_RDONLY); pf_check(fd>=0,"open run dump");
    ChiRunDumpHead h; pf_read_full(fd,&h,sizeof(h),"run dump header");
    pf_check(h.magic==CHI_RUN_DUMP_MAGIC && h.n==100000504 && h.runs==38647521,"100 MB replay fixture");
    std::vector<uint64_t> positions;
    auto remember=[&](uint64_t v){positions.push_back(v);};
    SweepImpl<decltype(remember)> sweep(h.n,remember,false);
    std::vector<ChiRunRecord> records(16384);
    for (uint64_t r=0; r<h.runs;) {
        size_t z=std::min<uint64_t>(h.runs-r,records.size());
        pf_read_full(fd,records.data(),z*sizeof(records[0]),"run records");
        for (size_t j=0;j<z;++j) {auto& q=records[j];sweep.advance(NRun{uint8_t(q.c),1,q.h,q.t},q.top,q.interior);}
        r+=z;
    }
    sweep.finish(); ::close(fd);
    pf_check(positions.size()==29716347,"100 MB witness count");
    std::vector<uint8_t> expected(13679143);
    fd=::open(argv[3],O_RDONLY);pf_read_full(fd,expected.data(),expected.size(),"pinned m5");::close(fd);
    // Alternate shapes on warm identical in-order positions. No per-add clock reads.
    for (int run=0;run<6;++run) {
        bool buckets=run%2;
        WitnessBitmap set(h.n,prefix,true,buckets ? chi_witness::bucket_count(h.n)*chi_witness::buffer_length(h.n)*8 : (h.n+7)/8,
                          buckets ? WitnessBitmap::OWN_FILE : WitnessBitmap::IMMEDIATE_BITMAP);
        ContainerOut out(prefix,1,true);
        const double start=tnow();
        for(auto v:positions)set.add(v);
        const double placed=tnow();
        rowfinish::write_chi(out,set,h.n,positions.size());
        const double ended=tnow();
        const auto& m=out.ms.back();
        std::vector<uint8_t> bytes(m.bytes);pf_pread_full(out.fd,bytes.data(),m.bytes,m.offset,"measured m5");
        pf_check(bytes==expected,"measured m5 differs");
        printf("REPLAY shape=%s rows=%llu witnesses=%zu bitmap_rmw=%zu placement_ns_per_row=%.3f sort_encode_ns_per_row=%.3f sum_ns_per_row=%.3f m5_exact=1\n",
               buckets?"bucket":"bitmap",(unsigned long long)h.n,positions.size(),buckets?0:positions.size(),
               (placed-start)*1e9/h.n,(ended-placed)*1e9/h.n,(ended-start)*1e9/h.n);
    }
}
