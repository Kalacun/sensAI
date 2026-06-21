module ohisje_hull(){
    difference(){
        cube([70, 100, 32], center = true);
        cube([66, 96, 28], center = true);
        
        
        
        }
    
    
    }
    
module luknje_vrh(){
    translate([-0.5, 0.5, 20]) cube(17, center=true);
    
    translate([0,-17.5,15]) cylinder(h=15, r=5.5, center=true);
    translate([12.5,-39,15]) cylinder(h=15, r=2.5, center=true);
    }

module gumb_luknja(){
linear_extrude(20) translate([-18,-23,20]) polygon(
    points = [
        [0,0],
        [10, 0],
        [10, 10],
        [0, 10],
        [0, 9],
        [9, 9],
        [9, 1],
        [0, 1]
        
        
    ]
);
}

module luknje_stran(){
    translate([-20,-50.1, 4.1]) cube([10, 16, 12]);
    translate([-5,-50.1, 4.1])cube([11,10,6]);
    translate([-5,41, 4.1])cube([11,10,6]);
    
    
    }

module ohisje(){
difference(){
        ohisje_hull();
        luknje_vrh();
        gumb_luknja();
        scale([-1, 1, 1]) gumb_luknja();
        luknje_stran();
        }

}

ohisje();