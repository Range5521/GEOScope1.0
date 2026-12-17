"""One MySQL row per short review thread, committed atomically with its task.

Use LangGraph's memory codec as a transactional buffer. No SQL connection
crosses a LangGraph executor thread and no Python pickle is involved.
"""
from typing import TypedDict
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command


class Journal(InMemorySaver):
    def __init__(self, s, thread):
        super().__init__()
        self.thread=thread
        row=s.one("SELECT * FROM kb_checkpoint WHERE thread_id=:t FOR UPDATE",t=thread)
        if row:
            version,codec=row["codec"].split("/")
            if version!="v1":
                raise ValueError("unknown checkpoint format")
            records,writes,blobs=self.serde.loads_typed((codec,row["contents"]))
            for ns,i,cp,meta,parent in records:
                self.storage[thread][ns][i]=(tuple(cp),tuple(meta),parent)
            for key,index,task,channel,val,path in writes:
                self.writes[tuple(key)][tuple(index)]=(task,channel,tuple(val),path)
            self.blobs.update({tuple(k):tuple(v) for k,v in blobs})

    def flush(self,s):
        records=[[ns,i,*record] for ns,items in self.storage[self.thread].items() for i,record in items.items()]
        writes=[[key,index,*value] for key,items in self.writes.items() for index,value in items.items()]
        codec,data=self.serde.dumps_typed([records,writes,list(self.blobs.items())])
        s.execute("""INSERT INTO kb_checkpoint(thread_id,codec,contents) VALUES(:t,:c,:v)
            ON DUPLICATE KEY UPDATE codec=:c,contents=:v""",t=self.thread,c="v1/"+codec,v=data)


class Review(TypedDict,total=False):
    task:int
    revision:int
    chunk:int
    issues:list[str]
    audit:int


def human(state):
    return {"audit":interrupt({k:state[k] for k in ("task","revision","chunk","issues")})}


def invoke(s,row,issues=None,audit=None):
    thread=f"kb:{row['space_id']}:review:{row['id']}"
    saver=Journal(s,thread)
    graph=StateGraph(Review)
    graph.add_node("G",human)
    graph.add_edge(START,"G")
    graph.add_edge("G",END)
    config={"configurable":{"thread_id":thread}}
    args=Command(resume=audit) if audit else dict(task=row["id"],revision=row["revision"],
                                                  chunk=row["chunk_id"],issues=issues)
    result=graph.compile(checkpointer=saver).invoke(args,config)
    if (result.get("revision")!=row["revision"] or
            (result.get("audit")!=audit if audit else not result.get("__interrupt__"))):
        raise ValueError("inconsistent review checkpoint")
    saver.flush(s)
