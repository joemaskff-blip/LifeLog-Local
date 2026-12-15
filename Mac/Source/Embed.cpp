#include <onnxruntime_cxx_api.h>
#include <cmath>
#include <iostream>
#include <vector>
#include <array>
int main(int argc,char** argv) try {
    if(argc!=2) return 1;
    Ort::Env env(ORT_LOGGING_LEVEL_ERROR,"lifelog");
    Ort::SessionOptions opts;
    opts.SetIntraOpNumThreads(1);
    opts.SetInterOpNumThreads(1);
    opts.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_EXTENDED);
    Ort::Session session(env,argv[1],opts);
    auto cpu=Ort::MemoryInfo::CreateCpu(OrtArenaAllocator,OrtMemTypeDefault);
    const char *keys[]={"input_ids","attention_mask","token_type_ids"},*out[]={"last_hidden_state"};
    int n;
    while(std::cin>>n){
        if(n<2 || n>512)return 2;
        std::vector<int64_t> ids(n),mask(n,1),zeros(n);
        for(auto &i:ids)if(!(std::cin>>i)||i<0||i>=21128)return 2;
        int64_t shape[]={1,n};
        std::vector<Ort::Value> inputs;
        for(auto v:{ids.data(),mask.data(),zeros.data()})
            inputs.push_back(Ort::Value::CreateTensor<int64_t>(cpu,v,n,shape,2));
        auto result=session.Run(Ort::RunOptions{nullptr},keys,inputs.data(),3,out,1);
        auto dims=result[0].GetTensorTypeAndShapeInfo().GetShape();
        if(dims.size()!=3 || dims.back()!=512)return 3;
        float *p=result[0].GetTensorMutableData<float>();
        double norm=0;
        for(int i=0;i<512;++i)norm+=p[i]*p[i];
        if(!std::isfinite(norm)||norm<1e-12)return 4;
        for(int i=0;i<512;++i)p[i]/=std::sqrt(norm);
        std::cout.write(reinterpret_cast<char*>(p),512*sizeof(float));
    }
    return 0;
} catch(...){return 5;}
