import unittest, datetime as dt, json
from unittest.mock import patch
from types import SimpleNamespace
import agent as a

class MeteoTests(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,12,27,4,25,tzinfo=a.UTC)
        self.cfg={"morning":"05:25","thresholds":{"gust":65,"snow24":5,"rain24":35,"rain1":15,"ice_temp":1,"change_temp":4,"change_rain":15}}
    def test_schedule_dst_and_dedup(self):
        self.assertTrue(a.morning_due(self.now,{},self.cfg))
        self.assertFalse(a.morning_due(self.now-dt.timedelta(minutes=1),{},self.cfg))
        self.assertFalse(a.morning_due(self.now,{"morning_sent":"2026-12-27"},self.cfg))
        self.assertTrue(a.morning_due(dt.datetime(2026,7,5,3,25,tzinfo=a.UTC),{},self.cfg))
    def test_model_missing_not_zero(self):
        h={"time":["2026-12-27T05:00","2026-12-27T06:00"]}
        for m,slug in a.MODELS.items():
            for f,key in a.FIELDS.items(): h[key+"_"+slug]=[7 if f=="temp" else 0,None if m=="ICON" else 8 if f=="temp" else 0]
        with patch("agent.get",return_value=json.dumps({"hourly":h}).encode()):
            r=a.model_forecast({"lat":45,"lon":14},self.now)
        self.assertEqual(len(r),2)
        self.assertEqual(r[1]["count"],2)
        self.assertEqual(r[1]["temp"],8)
        self.assertNotIn("ICON",r[1]["models"])
        daily=a.daily_summary(r); self.assertEqual(daily[0]["models"]["ICON"]["hours"],1)
    def test_observation(self):
        xml=b"<data><metData><domain_meteosiId>A</domain_meteosiId><domain_longTitle>Postaja</domain_longTitle><domain_lat>45</domain_lat><domain_lon>14</domain_lon><tsValid_issued_RFC822>27 Dec 2026 04:00:00 +0000</tsValid_issued_RFC822><t>2.6</t><t_state>0</t_state></metData></data>"
        self.assertEqual(a.observations(xml)["A"]["temp"],2.6)
    def test_cap_official_levels_and_polygon(self):
        info=lambda n,expires: f"<info><language>sl</language><headline>Veter</headline><onset>2026-12-27T00:00:00+01:00</onset><expires>{expires}</expires><parameter><valueName>awareness_level</valueName><value>{n}; color</value></parameter><area><areaDesc>Regija</areaDesc><polygon>44,13 46,13 46,15 44,15 44,13</polygon></area></info>"
        xml=('<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2"><status>Actual</status><msgType>Alert</msgType>'+info(1,"2026-12-28T00:00:00+01:00")+info(2,"2026-12-28T00:00:00+01:00")+info(3,"2026-12-26T00:00:00+01:00")+"</alert>").encode()
        r=a.cap(xml,[{"name":"Notri","lat":45,"lon":14},{"name":"Zunaj","lat":49,"lon":14}],self.now)
        self.assertEqual(len(r),1); self.assertEqual(r[0]["places"],["Notri"]);self.assertEqual(r[0]["level"],2)
    def test_risk(self):
        vals={"temp":0,"rain":20,"snow":6,"gust":85,"direction":45,"code":95}
        risks=a.risk([{"models":{"ECMWF":vals}}],self.cfg)
        self.assertEqual({x["key"] for x in risks},{"wind","bora","snow","rain","ice","storm"})
    def test_tracking_valid_lead(self):
        state={};target=a.hour(self.now)+dt.timedelta(hours=25)
        row={"time":a.iso(target),"models":{m:{"temp":i} for i,m in enumerate(a.MODELS)}}
        a.track(state,"Postojna",[row],None,self.now)
        obs={"time":a.iso(target-dt.timedelta(minutes=10)),"temp":1,"station":"Postojna"}
        stats=a.track(state,"Postojna",[],obs,target+dt.timedelta(minutes=17))
        self.assertEqual(stats["GFS"]["mae"],0);self.assertEqual(stats["ICON"]["bias"],1)
        self.assertEqual(a.track(state,"Postojna",[],obs,target+dt.timedelta(minutes=20))["GFS"]["n"],1)
    def test_telegram_mock(self):
        with patch("agent.get",return_value=b'{"ok":true}') as get:
            self.assertTrue(a.telegram("Test","fake_token","123")); self.assertIn(b"text=Test",get.call_args.args[1])
    def test_changes(self):
        rows=[{"time":a.iso(self.now+dt.timedelta(hours=i)),"temp":1,"rain":0} for i in range(24)]
        new=[dict(r,temp=7,rain=1) for r in rows]
        self.assertEqual({x["key"] for x in a.changes(rows,new,self.cfg)},{"change-temp","change-rain"})

if __name__=="__main__": unittest.main()
