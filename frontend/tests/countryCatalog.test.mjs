import {test} from 'node:test';
import assert from 'node:assert/strict';
import {countryCodes,matchesCountry} from '../src/countryCatalog.ts';
const names=new Intl.DisplayNames(['en'],{type:'region'});
test('all 249 country/territory filters select the correct country and never another coded country',()=>{
  assert.equal(countryCodes.length,249);
  assert.equal(new Set(countryCodes).size,249);
  for(const code of countryCodes){
    const series={country:names.of(code),countryCode:code};
    for(const other of countryCodes)assert.equal(matchesCountry(series,other),code===other);
    assert.ok(matchesCountry({country:names.of(code)},code));
    assert.ok(matchesCountry({country:code},code));
  }
});
test('territories and display names share the same list and comparison filter',()=>{
  assert.ok(matchesCountry({country:'United States',countryCode:'US',territoryCode:'PR'},'PR'));
  assert.ok(matchesCountry({country:'CO'},'CO'));
  assert.ok(matchesCountry({country:'United Kingdom'},'GB'));
  assert.ok(!matchesCountry({country:'United States'},'IN'));
  assert.ok(!matchesCountry({country:'unknown'},'AQ'));
});
