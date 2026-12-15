import plistlib,uuid,os
from pathlib import Path
os.chdir(Path(__file__).parent)
w=plistlib.loads(Path('template.plist').read_bytes())
A='WFWorkflowActions';P='WFWorkflowActionParameters';I='WFWorkflowActionIdentifier'
talk,date,fmt,save=w[A]
def ref(a):
 return dict(WFSerializationType='WFTextTokenAttachment',Value=dict(Type='ActionOutput',OutputUUID=a[P]['UUID']))
for kind,title in [('note','停顿随记'),('voice','保留原声')]:
 start={I:'is.workflow.actions.recordaudio',P:dict(UUID=str(uuid.uuid4()).upper(),WFRecordingStart='Immediately',WFRecordingEnd='On Tap',WFRecordingCompression='Normal')} if kind=='voice' else talk
 save[P]['WFInput']=ref(start)
 dest=save[P]['WFFileDestinationPath']['Value']
 dest['string']=kind+'_\ufffc'+('.txt' if kind=='note' else '.m4a')
 dest['attachmentsByRange']={'{%s, 1}'%(len(kind)+1):ref(fmt)['Value']}
 fmt[P]['WFInput']=ref(date)
 w[A]=[start,date,fmt,save,{I:'is.workflow.actions.nothing',P:{'UUID':str(uuid.uuid4()).upper()}}]
 w['WFWorkflowName']='LifeLog-'+title
 assert not save[P]['WFAskWhereToSave'] and not save[P]['WFSaveFileOverwrite']
 assert dest['string'].index('\ufffc')==len(kind)+1
 Path(kind+'.unsigned.shortcut').write_bytes(plistlib.dumps(w,fmt=plistlib.FMT_BINARY))
