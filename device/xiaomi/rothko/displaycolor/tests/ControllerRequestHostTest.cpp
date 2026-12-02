// Copyright (C) 2026 The LineageOS Project
// SPDX-License-Identifier: Apache-2.0
#include "Controller.h"
#include "StockDisplayFeature.h"
#include <chrono>
#include <stdexcept>

using namespace std::chrono_literals;
using namespace rothko::color;
namespace df = aidl::vendor::xiaomi::hardware::displayfeature_aidl;
using ndk::ScopedAStatus;

// Production path names never access host /data; persistence is unavailable.
extern "C" int hostOpen(const char*,int,...){return -1;}
extern "C" int hostOpenAt(int,const char*,int,...){return -1;}
void hostOemFeature(int32_t,int32_t);
std::atomic<bool> failSceneOnce{false}, sceneNeedsRetry{false}, modeBeforeSceneRetry{false};
std::atomic<int> sceneAttempts{0};
std::atomic<bool> histogramSceneKnown{false};
void hostHistogramScene(bool known){histogramSceneKnown.store(known);}
// Boundary fakes only; Controller.cpp and its request/worker logic are unchanged.
namespace aidl::vendor::xiaomi::hardware::displayfeature_aidl {
const char* IDisplayFeature::descriptor="host.oem";
const std::string IDisplayFeature::hash="e57e364757bc7b63a3a7e586585c5827115966d7";
const char* IDisplayFeatureCallback::descriptor="host.callback";
const std::string IDisplayFeatureCallback::hash=IDisplayFeature::hash;
IDisplayFeature::IDisplayFeature()=default;
IDisplayFeature::~IDisplayFeature()=default;
IDisplayFeatureCallback::IDisplayFeatureCallback()=default;
IDisplayFeatureCallback::~IDisplayFeatureCallback()=default;
BnDisplayFeatureCallback::BnDisplayFeatureCallback()=default;
BnDisplayFeatureCallback::~BnDisplayFeatureCallback()=default;
ndk::SpAIBinder BnDisplayFeatureCallback::createBinder(){return asBinder();}
ScopedAStatus BnDisplayFeatureCallback::getInterfaceVersion(int32_t* v){*v=2;return ScopedAStatus::ok();}
ScopedAStatus BnDisplayFeatureCallback::getInterfaceHash(std::string* v){*v=hash;return ScopedAStatus::ok();}
std::shared_ptr<IDisplayFeature> IDisplayFeature::fromBinder(const ndk::SpAIBinder& b){
    return std::shared_ptr<IDisplayFeature>(static_cast<IDisplayFeature*>(b.get()->object),[](auto*){});
}
}
struct Oem final:df::IDisplayFeature {
    std::shared_ptr<df::IDisplayFeatureCallback> callback;
    std::atomic<bool> autoEcho{true};
    std::atomic<bool> autoHlgEcho{true};
    std::atomic<int> hlgEnables{0};
    std::atomic<int> lastPowerMsg{-1};
    ScopedAStatus notifyBrightness(int32_t)override{return ScopedAStatus::ok();}
    ScopedAStatus registerCallback(int32_t,const std::shared_ptr<df::IDisplayFeatureCallback>& c)override{callback=c;return ScopedAStatus::ok();}
    void emit(int32_t event,int32_t value){callback->displayfeatureInfoChanged(event,value,0,0,0);}
    ScopedAStatus sendMessage(int32_t id,int32_t value,const std::string&)override{if(id==13)lastPowerMsg.store(value);return ScopedAStatus::ok();}
    ScopedAStatus sendPanelCommand(const std::string&)override{return ScopedAStatus::ok();}
    ScopedAStatus sendPostProcCommand(int32_t,int32_t)override{return ScopedAStatus::ok();}
    ScopedAStatus sendRefreshCommand()override{return ScopedAStatus::ok();}
    ScopedAStatus setFeature(int32_t,int32_t feature,int32_t value,int32_t cookie)override{
        hostOemFeature(feature,cookie);
        if(feature==10&&cookie==0){
            ++sceneAttempts;
            if(failSceneOnce.exchange(false)){
                sceneNeedsRetry.store(true);
                return ScopedAStatus::fromServiceSpecificError(1);
            }
            sceneNeedsRetry.store(false);
        }
        if(cookie==255&&feature>=0&&feature<=2&&sceneNeedsRetry.load())
            modeBeforeSceneRetry.store(true);
        if(cookie==255&&feature>=0&&feature<=2&&autoEcho.load()){
            emit(10000,0);
            const int intents[]={258,256,257};
            emit(30000,intents[feature]);
        }
        if(feature==64&&value!=0){
            ++hlgEnables;
            if(autoHlgEcho.load())emit(30000,275);
        }
        return ScopedAStatus::ok();
    }
    ScopedAStatus setFunction(int32_t,int32_t,int32_t,int32_t)override{return ScopedAStatus::ok();}
    ScopedAStatus sendGamePkgName(int32_t,int32_t,int32_t,const std::string&)override{return ScopedAStatus::ok();}
    ScopedAStatus getInterfaceVersion(int32_t* v)override{*v=2;return ScopedAStatus::ok();}
    ScopedAStatus getInterfaceHash(std::string* v)override{*v=hash;return ScopedAStatus::ok();}
};
Oem* oem=nullptr;
AIBinder* AServiceManager_checkService(const char*){return oem?oem->asBinder().get():nullptr;}

struct Gate {
    std::mutex mutex;
    std::condition_variable cv;
    bool armed=false,entered=false,released=false;
    void arm(){std::lock_guard l(mutex);armed=true;entered=false;released=false;}
    void pass(){std::unique_lock l(mutex);if(!armed)return;armed=false;entered=true;cv.notify_all();cv.wait(l,[&]{return released;});}
    void wait(){std::unique_lock l(mutex);if(!cv.wait_for(l,2s,[&]{return entered;}))throw std::runtime_error("worker gate not reached");}
    void release(){std::lock_guard l(mutex);released=true;cv.notify_all();}
} gate, oemGate;
void hostHistogramDrive(){gate.pass();}
void hostOemFeature(int32_t feature,int32_t cookie){if(feature==0&&cookie==255)oemGate.pass();}
std::weak_ptr<Controller> hostController;
struct Listener:bridge::IColorPolicyCallback {
    std::mutex mutex;
    int clears=0;
    int policies=0;
    int64_t lastPolicy=0;
    int32_t lastIntent=-1;
    std::atomic<bool> autoAccept{true};
    std::atomic<bool> failNextPolicy{false};
    ScopedAStatus onPolicy(int64_t,int64_t id,int32_t intent,bool)override{
        {
            std::lock_guard l(mutex);if(intent==-1)++clears;
            else {++policies;lastPolicy=id;lastIntent=intent;}
        }
        if(intent>=0&&failNextPolicy.exchange(false))
            return ScopedAStatus::fromServiceSpecificError(1);
        if(intent>=0&&autoAccept.load())if(auto c=hostController.lock()){
            bridge::DisplayState accepted;
            {std::lock_guard l(c->mMutex);accepted=*c->mState;accepted.sequence=c->mLastSequence+1;}
            accepted.profileKnown=true;accepted.profileRejected=false;
            accepted.policyRequestId=id;accepted.renderIntent=intent;
            accepted.dataspace=1;accepted.hwcResult=0;
            c->reportState(accepted);
        }
        return ScopedAStatus::ok();
    }
    int count(){std::lock_guard l(mutex);return clears;}
    int policyCount(){std::lock_guard l(mutex);return policies;}
    std::pair<int64_t,int32_t> policy(){std::lock_guard l(mutex);return {lastPolicy,lastIntent};}
};
template<class F> void until(F f,const char* message){
    auto deadline=std::chrono::steady_clock::now()+2s;
    while(!f()){if(std::chrono::steady_clock::now()>deadline)throw std::runtime_error(message);std::this_thread::sleep_for(1ms);}
}
void check(bool v,const char* message){if(!v)throw std::runtime_error(message);}
bridge::DisplayState scene(int64_t session,int64_t conn,int64_t seq,int output=1){
    bridge::DisplayState s;
    s.sfSession=session;s.connection=conn;s.sequence=seq*100;s.physicalId=4627039422300187648LL;
    s.connected=s.synchronizedState=s.contentKnown=s.enabled=s.managed=s.powerKnown=s.accepted=true;
    s.lastAttempted=2;s.outputCandidate=s.sdrCandidate=output;return s;
}
struct Fixture {
    std::shared_ptr<Oem> backend=std::make_shared<Oem>();
    std::shared_ptr<Controller> c;
    std::shared_ptr<Listener> listener=std::make_shared<Listener>();
    Fixture(){oem=backend.get();c=std::make_shared<Controller>();hostController=c;c->setListener(10,1,listener);c->reportState(scene(10,1,1));until([&]{return c->mReady.load();},"initial restore failed");}
    ~Fixture(){gate.release();oemGate.release();c.reset();oem=nullptr;}
    std::shared_ptr<Controller::Request> queued(){
        std::shared_ptr<Controller::Request> r;
        until([&]{std::lock_guard l(c->mMutex);r=c->mRequest;return r!=nullptr;},"request not admitted");return r;
    }
};

void staleTimeout(){
    Fixture f;
    gate.arm();f.c->reportState(scene(10,1,2,2));gate.wait();
    auto call=std::async(std::launch::async,[&]{return f.c->setMode(1,false);});
    auto request=f.queued();
    auto replacement=std::make_shared<Listener>();
    f.c->setListener(11,1,replacement);f.c->reportState(scene(11,1,1));
    gate.release();
    until([&]{return f.c->mReady.load();},"replacement did not restore");
    int before=replacement->count();
    f.c->abandonFromCaller(request,1); // Real timeout handler, explicit scheduler boundary.
    int after=replacement->count();
    f.c->finish(request,false,2); // Teardown of the blocked public caller on old code.
    check(!call.get().isOk(),"old request unexpectedly succeeded");
    check(before==after,"stale timeout cleared replacement policy");
}
void reconnectCompletesQueued(){
    Fixture f;
    gate.arm();f.c->reportState(scene(10,1,2,2));gate.wait();
    auto call=std::async(std::launch::async,[&]{return f.c->setMode(1,false);});
    auto request=f.queued();
    f.c->setListener(11,1,std::make_shared<Listener>());
    bool completed=call.wait_for(100ms)==std::future_status::ready;
    if(!completed)f.c->finish(request,false,1);
    gate.release();
    check(!call.get().isOk(),"replaced request succeeded");
    check(completed,"listener replacement silently dropped waiting request");
}
void requestDuringRestore(){
    Fixture f;
    gate.arm();f.c->reportState(scene(10,1,2,2));gate.wait();
    auto call=std::async(std::launch::async,[&]{return f.c->setMode(1,false);});
    auto request=f.queued();gate.release();
    bool completed=call.wait_for(2s)==std::future_status::ready;
    if(!completed)f.c->finish(request,false,1);
    bool ok=call.get().isOk();
    check(completed&&ok,"request admitted during automatic restore was lost");
    check(f.c->currentMode()==1,"requested mode not retained");
}
void oldCompletionCannotReleaseNew(){
    Fixture f;
    gate.arm();f.c->reportState(scene(10,1,2,2));gate.wait();
    auto first=std::async(std::launch::async,[&]{return f.c->setMode(1,false);});
    auto old=f.queued();
    f.c->setListener(11,1,std::make_shared<Listener>());f.c->reportState(scene(11,1,1));
    check(!first.get().isOk(),"old queued request not cancelled");gate.release();
    until([&]{return f.c->mReady.load();},"new restore unavailable");
    gate.arm();f.c->reportState(scene(11,1,2,2));gate.wait();
    auto second=std::async(std::launch::async,[&]{return f.c->setMode(2,false);});
    auto current=f.queued();
    f.c->finish(old,true,0);
    bool owns;
    {std::lock_guard l(f.c->mMutex);owns=f.c->mActiveRequest==current;}
    bool extra=f.c->setMode(1,false).isOk();
    gate.release();
    check(second.get().isOk(),"new request did not complete");
    check(owns&&!extra&&!old->ok,"stale completion released new admission or rewrote old failure");
}
void lateOemReturn(){
    Fixture f;
    oemGate.arm();
    auto call=std::async(std::launch::async,[&]{return f.c->setMode(1,false);});
    oemGate.wait();
    f.c->setListener(11,1,std::make_shared<Listener>());f.c->reportState(scene(11,1,1));
    bool completed=call.wait_for(100ms)==std::future_status::ready;
    oemGate.release();
    check(!call.get().isOk()&&completed,"blocked old OEM request kept its caller waiting");
    until([&]{return f.c->mReady.load();},"new generation did not restore after old OEM return");
    check(f.c->currentMode()==3,"old OEM return published old current mode");
}
void repeatedIdentityCancelsQueued(){
    Fixture f;
    gate.arm();f.c->reportState(scene(10,1,2,2));gate.wait();
    auto call=std::async(std::launch::async,[&]{return f.c->setMode(1,false);});
    auto request=f.queued();
    f.c->setListener(10,1,std::make_shared<Listener>());f.c->reportState(scene(10,1,1));
    bool completed=call.wait_for(100ms)==std::future_status::ready;
    gate.release();
    check(!call.get().isOk()&&completed,"reused public identity retained old request");
    until([&]{return f.c->mReady.load();},"same-identity registration failed to restore");
    check(f.c->currentMode()==3,"same-identity registration published stale user mode");
    f.c->abandonFromCaller(request,1);
    check(f.c->mReady.load(),"same-identity old timeout affected new generation");
}
void persistenceFailureKeepsActualSeparate(){
    Fixture f;
    check(!f.c->setMode(1,true).isOk(),"unavailable host persistence falsely succeeded");
    check(f.c->currentMode()==1&&f.c->defaultMode()==3,"persistence failure hid accepted mode or changed default");
}
void failedSceneMustBeRetried(){
    Fixture f;
    sceneAttempts.store(0);sceneNeedsRetry.store(false);modeBeforeSceneRetry.store(false);
    failSceneOnce.store(true);
    f.c->reportState(scene(10,1,2,2));
    until([&]{return !failSceneOnce.load();},"scene failure not injected");
    until([&]{return f.c->mReady.load();},"scene failure did not recover");
    check(sceneAttempts.load()>=2&&!modeBeforeSceneRetry.load(),
          "failed scene batch was cached as delivered; mode applied before retry");
    check(histogramSceneKnown.load(),"scene recovery left histogram sampling disabled");
}
void lateEchoStillWaitsForAcceptance(){
    Fixture f;
    f.backend->autoEcho.store(false);
    const int before=f.listener->policyCount();
    auto call=std::async(std::launch::async,[&]{return f.c->setMode(1,false);});
    check(call.wait_for(550ms)!=std::future_status::ready,
          "missing echo was accepted by an elapsed-time fallback");
    check(f.c->currentMode()!=1&&f.c->defaultMode()==3,
          "missing echo changed current/default mode");
    f.backend->emit(10000,0);
    f.backend->emit(30000,256);
    std::this_thread::sleep_for(100ms);
    check(f.listener->policyCount()==before,"unmatched late echo published a policy");
    f.backend->emit(30000,258);
    check(call.wait_for(2s)==std::future_status::ready&&call.get().isOk(),
          "matching late echo and SF acceptance did not complete request");
    check(f.listener->policyCount()==before+1,"late echo not published exactly once");
}
void missingEchoCannotSaveDefault(){
    Fixture f;
    f.backend->autoEcho.store(false);
    auto call=std::async(std::launch::async,[&]{return f.c->setMode(1,true);});
    check(call.wait_for(550ms)!=std::future_status::ready,
          "default request completed before observing an echo or apply timeout");
    check(call.wait_for(10s)==std::future_status::ready&&!call.get().isOk(),
          "request without an echo did not fail within apply deadline");
    check(f.c->currentMode()==-1&&f.c->defaultMode()==3,
          "unknown OEM outcome changed current/default mode");
}
void echoWaitsForSoftwareAcceptance(){
    Fixture f;
    f.backend->autoEcho.store(false);
    f.listener->autoAccept.store(false);
    const int before=f.listener->policyCount();
    oemGate.arm();
    auto call=std::async(std::launch::async,[&]{return f.c->setMode(1,false);});
    oemGate.wait();
    f.backend->emit(10000,0);
    f.backend->emit(30000,258);
    oemGate.release();
    until([&]{return f.listener->policyCount()>before;},"echo did not publish policy");
    check(call.wait_for(100ms)!=std::future_status::ready,"echo bypassed SF/HWC acceptance");
    auto accepted=scene(10,1,2);
    accepted.profileKnown=true;
    accepted.policyRequestId=f.listener->policy().first;
    accepted.renderIntent=258;accepted.dataspace=1;accepted.hwcResult=0;
    f.c->reportState(accepted);
    check(call.wait_for(2s)==std::future_status::ready&&call.get().isOk(),
          "matching SF/HWC acceptance did not complete request");
}
void policyDeliveryFailureCompletesCaller(){
    Fixture f;
    f.listener->failNextPolicy.store(true);
    auto call=std::async(std::launch::async,[&]{return f.c->setMode(1,true);});
    const bool prompt=call.wait_for(1s)==std::future_status::ready;
    const bool ok=call.get().isOk();
    check(prompt&&!ok,"failed policy delivery left caller waiting for an impossible acknowledgement");
    check(f.c->currentMode()==-1&&f.c->defaultMode()==3,
          "failed policy delivery published current/default mode");
}
void gamutDeliveryFailureInvalidatesCurrent(){
    Fixture f;
    const int before=f.listener->policyCount();
    f.listener->failNextPolicy.store(true);
    f.backend->emit(10000,1);
    until([&]{return f.listener->policyCount()>before;},"gamut policy was not attempted");
    until([&]{return f.c->currentMode()==-1;},
          "failed gamut policy delivery retained a confirmed current mode");
    live::DisplayMode mode;
    DisplayModes service(f.c);
    check(!service.getCurrentDisplayMode(&mode).isOk()&&f.c->defaultMode()==3,
          "delivery failure exposed an available current mode or changed default");
}
void callerTimeoutInvalidatesBlockedCurrent(){
    Fixture f;
    oemGate.arm();
    auto call=std::async(std::launch::async,[&]{return f.c->setMode(1,true);});
    oemGate.wait();
    std::shared_ptr<Controller::Request> request;
    {std::lock_guard l(f.c->mMutex);request=f.c->mActiveRequest;}
    check(request!=nullptr,"blocked OEM request lost admission ownership");
    // Invoke the real caller deadline handler while OEM IPC is still blocked.
    // This avoids sleeping for 12 seconds without changing production timing.
    f.c->abandonFromCaller(request,1);
    live::DisplayMode mode;
    DisplayModes service(f.c);
    const bool unavailable=!service.getCurrentDisplayMode(&mode).isOk();
    const bool unchanged=f.c->defaultMode()==3;
    oemGate.release();
    const bool ok=call.get().isOk();
    check(unavailable&&unchanged,
          "caller timeout exposed stale current mode while OEM remained blocked");
    check(!ok&&f.c->currentMode()==-1&&f.c->defaultMode()==3,
          "late OEM return confirmed or saved the abandoned request");
}
void hlgCallbackAndSdrRestore(){
    Fixture f;
    const int before=f.listener->policyCount();
    auto h=scene(10,1,2);h.hdrCandidate=3;
    f.c->reportState(h);
    until([&]{return f.listener->policyCount()>before&&f.listener->policy().second==275;},
          "new HLG echo was not forwarded");
    check(f.c->defaultMode()==3,"HDR changed saved SDR mode");
    check(!f.c->mReady.load(),"HDR enabled SDR user writes");
    f.c->reportState(scene(10,1,3));
    until([&]{return f.c->mReady.load()&&f.listener->policy().second==257;},
          "leaving HLG did not restore SDR");
    check(f.c->defaultMode()==3,"HDR persisted as user mode");
}
void hlgRejectsOldEcho(){
    Fixture f;f.backend->autoHlgEcho=false;
    f.backend->emit(30000,275); // A callback from before this HDR scene.
    const int before=f.listener->policyCount();
    auto h=scene(10,1,2);h.hdrCandidate=4;f.c->reportState(h);
    until([&]{return f.backend->hlgEnables.load()>0;},"HLG batch was not sent");
    std::this_thread::sleep_for(75ms);
    check(f.listener->policyCount()==before,"old HLG echo authorized a new scene");
    f.backend->emit(30000,275);
    until([&]{return f.listener->policy().second==275;},"fresh HLG echo was ignored");
}
void hlgHwcRejectionStopsPolicy(){
    Fixture f;f.listener->autoAccept=false;
    const int before=f.listener->policyCount();
    auto h=scene(10,1,2);h.hdrCandidate=3;f.c->reportState(h);
    until([&]{return f.listener->policyCount()>before;},"HLG policy not offered");
    const int clears=f.listener->count();
    {std::lock_guard l(f.c->mMutex);h=*f.c->mState;h.sequence=f.c->mLastSequence+1;}
    h.policyRequestId=f.listener->policy().first;h.profileRejected=true;
    h.profileKnown=false;f.c->reportState(h);
    until([&]{return f.listener->count()>clears;},"rejected HLG policy not cleared");
    const int count=f.listener->policyCount();f.backend->emit(30000,275);
    std::this_thread::sleep_for(75ms);
    check(f.listener->policyCount()==count,"rejected HLG policy retried in same scene");
    check(f.c->defaultMode()==3,"rejected HDR changed user default");
}
void clientHlgNeverOffersHardwareIntent(){
    Fixture f;const int before=f.listener->policyCount();
    auto h=scene(10,1,2);h.hdrCandidate=3;h.forceHdrClientComposition=true;
    f.c->reportState(h);
    until([&]{return f.backend->hlgEnables.load()>0;},"HLG batch not reached");
    std::this_thread::sleep_for(75ms);
    check(f.listener->policyCount()==before,"client HDR got hardware HLG policy");
}
void activeHlgYieldsToClientThenRearms(){
    Fixture f;
    auto h=scene(10,1,2);h.hdrCandidate=3;
    f.c->reportState(h);
    until([&]{return f.listener->policy().second==275;},"initial HLG policy not offered");
    const auto initial=f.listener->policy().first;
    auto nextScene=[&](bool force) {
        std::lock_guard l(f.c->mMutex);
        auto next=*f.c->mState;
        next.sequence=f.c->mLastSequence+1;
        next.forceHdrClientComposition=force;
        return next;
    };
    until([&]{
        std::lock_guard l(f.c->mMutex);
        return f.c->mState->policyRequestId==initial;
    },"initial HLG policy was not acknowledged");
    f.backend->autoHlgEcho=false;
    const int clears=f.listener->count();
    f.c->reportState(nextScene(true));
    until([&]{return f.listener->count()>clears;},"active HLG policy survived forced client");
    const int before=f.listener->policyCount();
    f.backend->emit(30000,275); // While client composition is still in force.
    const int enabled=f.backend->hlgEnables.load();
    f.c->reportState(nextScene(false));
    until([&]{return f.backend->hlgEnables.load()>enabled;},"HLG reentry was not armed");
    std::this_thread::sleep_for(75ms);
    check(f.listener->policyCount()==before,"client-scene echo authorized reentry");
    f.backend->emit(30000,275);
    until([&]{return f.listener->policyCount()>before&&f.listener->policy().second==275;},"fresh HLG echo did not reenable policy");
    check(f.listener->policy().first>initial&&f.c->defaultMode()==3,
          "HLG reentry reused the first lease or changed the saved SDR mode");
}
void hlgRearmsAfterSurfaceFlingerRestart(){
    Fixture f;
    auto old=scene(10,1,2);old.hdrCandidate=3;
    f.c->reportState(old);
    until([&]{return f.listener->policy().second==275;},"old HLG policy missing");
    const auto oldId=f.listener->policy().first;
    f.backend->autoHlgEcho=false;
    f.backend->emit(30000,275); // Old generation's final echo.
    const int enables=f.backend->hlgEnables.load();
    auto replacement=std::make_shared<Listener>();
    f.c->setListener(11,1,replacement); // Same ordinal, different SF session.
    auto next=scene(11,1,1);next.hdrCandidate=3;
    f.c->reportState(next);
    until([&]{return f.backend->hlgEnables.load()>enables;},"new HLG batch missing");
    old.sequence+=100;
    old.policyRequestId=oldId;
    old.profileKnown=true;
    old.renderIntent=275;
    f.c->reportState(old);
    std::this_thread::sleep_for(75ms);
    check(replacement->policyCount()==0,"old SF report or echo authorized replacement");
    f.backend->emit(30000,275);
    until([&]{return replacement->policy().second==275;},"replacement ignored fresh echo");
    check(replacement->policy().first>oldId,"replacement reused old HLG policy ID");
}
void dozeResumeClearsUnresolvedAndRestoreDoesNotPoison(){
    Fixture f;
    f.backend->autoEcho.store(false);
    // Interrupting an automatic restore on scene change must not poison mUnresolvedIntent.
    f.c->reportState(scene(10,1,2,2));
    until([&]{return !f.c->mReady.load();},"automatic restore did not start");
    auto doze=scene(10,1,3,2);doze.lastAttempted=4; // DOZE_SUSPEND
    f.c->reportState(doze);
    until([&]{return f.backend->lastPowerMsg.load()==3;},"DOZE_SUSPEND not sent to OEM");
    // Wait for one full worker pass past previousPower = state->lastAttempted (L747 -> L748).
    gate.arm();gate.wait();gate.release();
    check(f.c->mUnresolvedIntent.load()==-1,"interrupted automatic restore poisoned unresolved intent");
    // Even if a user request previously left an unresolved intent, DozeSuspend -> On clears it.
    f.c->mUnresolvedIntent.store(257);
    f.backend->autoEcho.store(true);
    f.c->reportState(scene(10,1,4,2)); // DOZE_SUSPEND -> ON
    until([&]{return f.c->mReady.load();},"DozeSuspend -> On did not clear unresolved intent");
    check(f.c->mUnresolvedIntent.load()==-1,"unresolved intent remained set after DozeSuspend -> On");
}
void redundantWcgEchoDoesNotRepublish(){
    Fixture f;
    const int before=f.listener->policyCount();
    // Repeated same-value WCG callbacks (e.g. DisplayFeatureHal echoing wcg=0 on
    // HIST_GRAY_STATE feature 56) must not republish SF policy or churn histogram state.
    f.backend->emit(10000,0);
    f.backend->emit(10000,0);
    gate.arm();gate.wait();gate.release();
    gate.arm();gate.wait();gate.release();
    check(f.listener->policyCount()==before,"redundant WCG echo triggered SF policy republish");
    // A real WCG transition (0 -> 1) must still republish immediately.
    f.backend->emit(10000,1);
    until([&]{return f.listener->policyCount()==before+1;},"real WCG transition was not published");
}
int main(int argc,char** argv){
    std::string which=argc>1?argv[1]:"all";
    int failed=0,ran=0;
    for(auto [name,test]:std::vector<std::pair<const char*,void(*)()>>{
            {"stale-timeout",staleTimeout},{"reconnect-queued",reconnectCompletesQueued},
            {"restore-queue",requestDuringRestore},
            {"stale-completion",oldCompletionCannotReleaseNew},{"late-oem",lateOemReturn},
            {"same-identity",repeatedIdentityCancelsQueued},{"persistence-failure",persistenceFailureKeepsActualSeparate},
            {"failed-scene-retry",failedSceneMustBeRetried},
            {"late-echo-acceptance",lateEchoStillWaitsForAcceptance},
            {"missing-echo-default",missingEchoCannotSaveDefault},
            {"echo-software-acceptance",echoWaitsForSoftwareAcceptance},
            {"policy-delivery-failure",policyDeliveryFailureCompletesCaller},
            {"gamut-delivery-failure",gamutDeliveryFailureInvalidatesCurrent},
            {"blocked-caller-timeout",callerTimeoutInvalidatesBlockedCurrent},
            {"hlg-callback-sdr-restore",hlgCallbackAndSdrRestore},
            {"hlg-old-echo",hlgRejectsOldEcho},
            {"hlg-hwc-rejection",hlgHwcRejectionStopsPolicy},
            {"hlg-client-excluded",clientHlgNeverOffersHardwareIntent},
            {"hlg-client-reentry",activeHlgYieldsToClientThenRearms},
            {"hlg-sf-restart",hlgRearmsAfterSurfaceFlingerRestart},
            {"doze-resume-unresolved",dozeResumeClearsUnresolvedAndRestoreDoesNotPoison},
            {"redundant-wcg-no-republish",redundantWcgEchoDoesNotRepublish}}){
        if(which!="all"&&which!=name)continue;
        ++ran;
        try{test();std::cout<<"PASS "<<name<<'\n';}
        catch(const std::exception& e){++failed;gate.release();oemGate.release();std::cerr<<"FAIL "<<name<<": "<<e.what()<<'\n';}
    }
    return failed||!ran?1:0;
}
