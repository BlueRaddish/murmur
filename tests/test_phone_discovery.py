"""Run directly. Windows Bluetooth fixtures exercise both search modes without pairing."""
from datetime import datetime, timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import phone_bluetooth as bt


def device(address,kind=0x5a020c,paired=True,age=None,connected=False):
    d = bt.Device(address=address,device_class=kind,authenticated=paired,
                  connected=connected,remembered=True,name='Phone')
    if age is not None:
        when = datetime.now()-timedelta(seconds=age)
        d.last_seen.parts[:] = (when.year,when.month,0,when.day,when.hour,when.minute,when.second,0)
    return d


class Discovery(unittest.TestCase):
    def test_cache_keeps_unknown_paired_but_filters_accessories(self):
        devices = [device(1),device(2,0),device(3,0x0404),device(4,0x0540),
                   device(5,paired=False,age=0),device(6,0x011c,connected=True)]
        with patch.object(bt,'_devices',return_value=devices) as scan:
            rows = bt.companion_devices()
            scan.assert_called_once_with(False)
            self.assertEqual([r['address'][-2:] for r in rows],['01','02','06'])
            self.assertEqual([r['nearby'] for r in rows],[False,False,True])
            # The diagnostic and CLI still accept all authenticated device classes.
            paired = bt.paired_devices()
            self.assertEqual(len(paired),5)
            self.assertEqual(paired[0],{'name':'Phone','address':'00:00:00:00:00:01'})

    def test_inquiry_never_treats_remembered_as_paired(self):
        devices = [device(1,paired=False,age=0),device(2,paired=False,age=600),
                   device(3,paired=False),device(4,age=610),device(5,0x0404,False,0)]
        with patch.object(bt,'_devices',return_value=devices) as scan:
            rows = bt.companion_devices(True)
            scan.assert_called_once_with(True)
            self.assertEqual(rows,[
                {'name':'Phone','address':'00:00:00:00:00:01','paired':False,'nearby':True},
                {'name':'Phone','address':'00:00:00:00:00:04','paired':True,'nearby':False}])

    def test_win32_search_flags_and_cleanup(self):
        with patch.object(bt.C,'WinDLL',create=True) as dll, patch.object(bt.C,'get_last_error',return_value=259,create=True):
            api = dll.return_value
            def first(params,entry):
                search = params._obj
                flags.append((search.inquiry,search.unknown,search.timeout))
                entry._obj.authenticated = True
                return 123
            api.BluetoothFindFirstDevice.side_effect = first
            api.BluetoothFindNextDevice.return_value = False
            flags = []
            for inquiry in (False,True):
                self.assertEqual(len(bt._devices(inquiry)),1)
            self.assertEqual(flags,[(0,0,0),(1,1,3)])
            self.assertEqual(api.BluetoothFindDeviceClose.call_count,2)


if __name__=='__main__':
    unittest.main()
