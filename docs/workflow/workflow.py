"""SehaRadar workflow diagram for the README (https://diagrams.mingrammer.com/).

Regenerate with Graphviz installed:  pip install diagrams && python docs/workflow/workflow.py
Solid arrows are built, dashed arrows are planned, cyan arrows are where you act.
Everything except the external services runs in Docker on the InterServer VPS.
"""

from pathlib import Path

from diagrams import Cluster, Diagram, Edge
from diagrams.generic.device import Mobile
from diagrams.onprem.client import User, Users
from diagrams.onprem.compute import Server
from diagrams.onprem.database import Mysql, Postgresql
from diagrams.onprem.network import Internet
from diagrams.programming.flowchart import Decision, Document, Inspection, PredefinedProcess
from diagrams.saas.social import Facebook, Twitter

OUT = Path(__file__).with_name("seharadar-workflow")
BUILT = {"color": "#0d5075", "penwidth": "1.6"}
PLANNED = {"color": "#6b7f90", "style": "dashed", "penwidth": "1.6"}
YOU = {"color": "#1aa7c9", "penwidth": "2.4", "fontcolor": "#0d5075"}

graph = {"fontsize": "26", "fontname": "Helvetica-Bold", "fontcolor": "#0d5075", "bgcolor": "white",
         "pad": "0.5", "nodesep": "0.45", "ranksep": "0.75", "splines": "spline", "labelloc": "t",
         "label": "SehaRadar workflow\n"
                  "solid = built   ·   dashed = planned   ·   cyan = you act   ·   runs on an InterServer VPS (Docker)\n"}
node = {"fontsize": "13", "fontname": "Helvetica"}
edge = {"fontsize": "12", "fontname": "Helvetica"}


def stage(title):
    return Cluster(title, graph_attr={"fontsize": "16", "fontname": "Helvetica-Bold", "fontcolor": "#0b1a27",
                                      "bgcolor": "#eef3f7", "pencolor": "#c3d0dc", "style": "rounded",
                                      "labeljust": "l"})


with Diagram("", filename=str(OUT), outformat="png", show=False, direction="LR",
             graph_attr=graph, node_attr=node, edge_attr=edge):
    with stage("1 · Find (daily)"):
        sources = Internet("Health sources\nWHO, CDC, ECDC,\nReliefWeb, BBC…")
        watcher = Server("ChangeDetection.io\nnew article links")
        browser = Server("Guarded Chrome\nreads the article")

    with stage("2 · Screen"):
        relevance = Decision("classifier.dev\nhealth news?")
        skipped = Document("Skipped list\n(generate anyway)")
        duplicates = Inspection("OpenAI embeddings\nduplicate warning")

    with stage("3 · Write"):
        writer = PredefinedProcess("OpenAI text model\nArabic brief + topic")
        database = Postgresql("PostgreSQL\nstories & history")

    with stage("4 · Review"):
        editor = User("You in EpiNews\nedit · publish · draft · reject")

    with stage("5 · Picture"):
        photo = Document("Source photo\n(planned)")
        painter = PredefinedProcess("OpenAI image\npaper-cut collage")

    with stage("6 · Website"):
        ghost = Server("Ghost\npost + topic tag")
        ghost_db = Mysql("Ghost MySQL")

    with stage("7 · Social media"):
        buffer = PredefinedProcess("Buffer API")
        meta = PredefinedProcess("Meta Graph API")
        x = Twitter("X")
        linkedin = Mobile("LinkedIn")
        facebook = Facebook("Facebook Page")
        instagram = Mobile("Instagram")

    with stage("8 · Weekly email (Sunday, Saudi time)"):
        issue = Document("Ghost draft\nMMWR-week issue")
        brevo = PredefinedProcess("Brevo\nRSS campaign")
        readers = Users("Subscribers")

    sources >> Edge(label="RSS / pages", **BUILT) >> watcher >> Edge(**BUILT) >> browser
    browser >> Edge(**BUILT) >> relevance
    relevance >> Edge(label="surely not", **BUILT) >> skipped
    relevance >> Edge(label="health / unsure", **BUILT) >> duplicates
    duplicates >> Edge(**BUILT) >> writer >> Edge(label="save", **BUILT) >> database
    database >> Edge(label="review queue", **YOU) >> editor
    editor >> Edge(label="approve", **BUILT) >> painter
    editor >> Edge(label="licensed photo?", **PLANNED) >> photo
    photo >> Edge(label="credited", **PLANNED) >> ghost
    painter >> Edge(label="otherwise", **BUILT) >> ghost
    ghost - Edge(**BUILT) - ghost_db
    ghost >> Edge(label="post published", **PLANNED) >> buffer
    ghost >> Edge(label="post published", **PLANNED) >> meta
    buffer >> Edge(**PLANNED) >> [x, linkedin]
    meta >> Edge(**PLANNED) >> [facebook, instagram]
    database >> Edge(label="every Sunday", **BUILT) >> issue
    issue >> Edge(label="you finish & publish → RSS", **YOU) >> brevo
    brevo >> Edge(**PLANNED) >> readers
